# E11-S1 — SEC EDGAR check of FMP's US statements: originals vs restatements

Generated 2026-12-22T23:05:29+00:00 by `scripts/backtest/sec_restatement_check.py`.

Command: `python scripts/backtest/sec_restatement_check.py run --fetch`

## Inputs

- income: `income_statement` build `38589d0e972f2ac4` (backtest_eligible False)
- balance: `balance_sheet_statement` build `04c6bfa65b6e4e01` (backtest_eligible False)
- cashflow: `cash_flow_statement` build `d71704886687e0ef` (backtest_eligible False)
- SEC company facts: `backtest-data/raw/sec_companyfacts/ingest=20261222T230418Z` (60 of 60 companies with facts; not found: none)
- Sample: 60 companies, seed `e11-s1-sec-restatement`; sectors {'Basic Materials': 6, 'Communication Services': 6, 'Consumer Cyclical': 6, 'Consumer Defensive': 6, 'Energy': 6, 'Financial Services': 6, 'Healthcare': 6, 'Industrials': 6, 'Real Estate': 5, 'Technology': 4, 'Utilities': 3}; history {'FMP history >= 30 y': 20, 'FMP history 17-29 y': 20, 'FMP history <= 16 y': 20}
- Rows ending before 2008-01-01 skipped (no XBRL original possible): 7230
- Line items compared: revenue, gross_profit, operating_income, net_income, eps_diluted, total_assets, shareholders_equity, operating_cash_flow, capex; not mapped: total_debt. Agreement tolerance 0.5%.

## Verdict (pre-registered rule)

**LOOKAHEAD_MATERIAL** — pooled lookahead rate on FILED rows 2.5% over 24033 comparable comparisons. Rule: pooled <= 1%, every line item (>= 100 comparisons) <= 2%, at least 1000 comparisons.

### What it would mean for `backtest_eligible`

- Keep backtest_eligible = false for the US statement builds: FMP serves values that were not public on the filing date the lake uses as available_at.
- Options, each a person's decision and each a new curator or build version, never an edit: (1) re-date restated periods to the SEC filing where FMP's value first appeared (needs SEC company facts as an approved dataset); (2) serve SEC first-filed values for the mapped core items instead of FMP's; (3) restrict eligibility to the items and eras below the rule.
- Line items over the per-item limit: gross_profit, net_income, operating_income, revenue.
- This script changes nothing: approval is a person editing governance/providers/fmp-datasets.toml.

## Results (FILED rows)

All classes, all qualities: {'OK': 21143, 'LOOKAHEAD_RISK': 618, 'RESTATED_BUT_DATED': 2, 'SPLIT_ADJUSTED': 199, 'DEFINITION_OTHER': 2155, 'NO_SEC_FACT': 14228, 'NO_SEC_ORIGINAL': 1732, 'NO_FMP_VALUE': 0}.

FMP filing date vs SEC original filing (one per period): {'same_day': 8967, 'fmp_later': 41, 'fmp_earlier': 40, 'within_3_days': 17}.

Lookahead rows: FMP's value first public on SEC a median 364 days (max 1514) after the lake's filing date.

### Per line item

| Item | Comparable | OK | Lookahead risk | Restated but dated | Split-adjusted | Definition/other | No SEC fact | Lookahead rate | Other rate | Restated periods |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| capex | 1117 | 973 | 8 | 0 | 0 | 136 | 3188 | 0.7% | 12.2% | 49 |
| eps_diluted | 3379 | 2617 | 61 | 0 | 199 | 502 | 746 | 1.8% | 14.9% | 247 |
| gross_profit | 1425 | 1250 | 54 | 0 | 0 | 121 | 2721 | 3.8% | 8.5% | 96 |
| net_income | 3448 | 2984 | 107 | 0 | 0 | 357 | 722 | 3.1% | 10.3% | 385 |
| operating_cash_flow | 1597 | 1553 | 21 | 0 | 0 | 23 | 2700 | 1.3% | 1.4% | 115 |
| operating_income | 2568 | 2084 | 133 | 0 | 0 | 351 | 1667 | 5.2% | 13.7% | 269 |
| revenue | 3148 | 2466 | 184 | 0 | 0 | 498 | 1019 | 5.8% | 15.8% | 373 |
| shareholders_equity | 3456 | 3324 | 21 | 0 | 0 | 111 | 829 | 0.6% | 3.2% | 77 |
| total_assets | 3895 | 3832 | 20 | 2 | 0 | 41 | 428 | 0.5% | 1.1% | 77 |

### Per era (period-end year)

| Era | Comparable | OK | Lookahead risk | Restated but dated | Split-adjusted | Definition/other | No SEC fact | Lookahead rate | Other rate | Restated periods |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 2008-2010 | 1236 | 1087 | 36 | 0 | 18 | 95 | 2877 | 2.9% | 7.7% | 113 |
| 2011-2013 | 3656 | 3147 | 141 | 0 | 64 | 304 | 1760 | 3.9% | 8.3% | 382 |
| 2014-2016 | 4015 | 3555 | 95 | 0 | 41 | 324 | 1844 | 2.4% | 8.1% | 332 |
| 2017-2019 | 4401 | 3795 | 139 | 0 | 44 | 423 | 1974 | 3.2% | 9.6% | 354 |
| 2020-2022 | 4786 | 4175 | 128 | 2 | 20 | 461 | 2581 | 2.7% | 9.6% | 295 |
| 2023+ | 5939 | 5324 | 70 | 0 | 12 | 533 | 2984 | 1.2% | 9.0% | 212 |

### Per filing year (FMP filing date)

| Filing year | Comparable | OK | Lookahead risk | Restated but dated | Split-adjusted | Definition/other | No SEC fact | Lookahead rate | Other rate | Restated periods |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 2008 | 0 | 0 | 0 | 0 | 0 | 0 | 927 |  |  | 0 |
| 2009 | 215 | 180 | 9 | 0 | 3 | 23 | 1020 | 4.2% | 10.7% | 26 |
| 2010 | 708 | 638 | 20 | 0 | 10 | 40 | 701 | 2.8% | 5.7% | 67 |
| 2011 | 1072 | 941 | 26 | 0 | 18 | 87 | 588 | 2.4% | 8.1% | 80 |
| 2012 | 1220 | 1056 | 40 | 0 | 25 | 99 | 561 | 3.3% | 8.1% | 133 |
| 2013 | 1219 | 1030 | 71 | 0 | 19 | 99 | 588 | 5.8% | 8.1% | 150 |
| 2014 | 1322 | 1165 | 37 | 0 | 17 | 103 | 625 | 2.8% | 7.8% | 104 |
| 2015 | 1330 | 1182 | 22 | 0 | 17 | 109 | 613 | 1.7% | 8.2% | 77 |
| 2016 | 1342 | 1186 | 30 | 0 | 9 | 117 | 613 | 2.2% | 8.7% | 130 |
| 2017 | 1365 | 1167 | 60 | 0 | 15 | 123 | 606 | 4.4% | 9.0% | 159 |
| 2018 | 1417 | 1216 | 44 | 0 | 17 | 140 | 632 | 3.1% | 9.9% | 121 |
| 2019 | 1533 | 1333 | 45 | 0 | 13 | 142 | 704 | 2.9% | 9.3% | 102 |
| 2020 | 1627 | 1426 | 33 | 0 | 12 | 156 | 716 | 2.0% | 9.6% | 104 |
| 2021 | 1657 | 1451 | 35 | 0 | 6 | 165 | 819 | 2.1% | 10.0% | 88 |
| 2022 | 1588 | 1378 | 46 | 2 | 5 | 157 | 916 | 2.9% | 9.9% | 98 |
| 2023 | 1617 | 1398 | 44 | 0 | 4 | 171 | 882 | 2.7% | 10.6% | 87 |
| 2024 | 1657 | 1465 | 35 | 0 | 4 | 153 | 839 | 2.1% | 9.2% | 84 |
| 2025 | 1590 | 1434 | 10 | 0 | 5 | 141 | 830 | 0.6% | 8.9% | 63 |
| 2026 | 1554 | 1437 | 2 | 0 | 0 | 115 | 840 | 0.1% | 7.4% | 15 |

### Per frequency

| Freq | Comparable | OK | Lookahead risk | Restated but dated | Split-adjusted | Definition/other | No SEC fact | Lookahead rate | Other rate | Restated periods |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| annual | 5760 | 4962 | 193 | 1 | 48 | 556 | 1495 | 3.4% | 9.7% | 488 |
| quarter | 18273 | 16121 | 416 | 1 | 151 | 1584 | 12525 | 2.3% | 8.7% | 1200 |

### Per fiscal period

| Period | Comparable | OK | Lookahead risk | Restated but dated | Split-adjusted | Definition/other | No SEC fact | Lookahead rate | Other rate | Restated periods |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| FY | 5760 | 4962 | 193 | 1 | 48 | 556 | 1495 | 3.4% | 9.7% | 488 |
| Q1 | 5797 | 5167 | 134 | 0 | 41 | 455 | 1900 | 2.3% | 7.8% | 418 |
| Q2 | 4786 | 4170 | 122 | 0 | 39 | 455 | 2994 | 2.5% | 9.5% | 338 |
| Q3 | 4846 | 4245 | 131 | 0 | 42 | 428 | 2975 | 2.7% | 8.8% | 291 |
| Q4 | 2844 | 2539 | 29 | 1 | 29 | 246 | 4656 | 1.0% | 8.6% | 153 |

### Per sector

| Sector | Comparable | OK | Lookahead risk | Restated but dated | Split-adjusted | Definition/other | No SEC fact | Lookahead rate | Other rate | Restated periods |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Basic Materials | 2714 | 2299 | 70 | 0 | 0 | 345 | 1425 | 2.6% | 12.7% | 195 |
| Communication Services | 2626 | 2290 | 62 | 0 | 72 | 202 | 1293 | 2.4% | 7.7% | 188 |
| Consumer Cyclical | 2884 | 2595 | 103 | 0 | 1 | 185 | 969 | 3.6% | 6.4% | 237 |
| Consumer Defensive | 2115 | 1925 | 61 | 0 | 0 | 129 | 1529 | 2.9% | 6.1% | 138 |
| Energy | 2247 | 1883 | 42 | 0 | 8 | 314 | 1574 | 1.9% | 14.0% | 210 |
| Financial Services | 1550 | 1329 | 49 | 2 | 1 | 169 | 2189 | 3.2% | 10.9% | 109 |
| Healthcare | 2647 | 2400 | 68 | 0 | 58 | 121 | 1151 | 2.6% | 4.6% | 154 |
| Industrials | 2642 | 2467 | 28 | 0 | 10 | 137 | 938 | 1.1% | 5.2% | 93 |
| Real Estate | 1647 | 1311 | 39 | 0 | 1 | 296 | 1424 | 2.4% | 18.0% | 164 |
| Technology | 1748 | 1592 | 39 | 0 | 48 | 69 | 762 | 2.2% | 4.0% | 80 |
| Utilities | 1213 | 992 | 48 | 0 | 0 | 173 | 766 | 4.0% | 14.3% | 120 |

### Per company

| Symbol | Comparable | OK | Lookahead risk | Restated but dated | Split-adjusted | Definition/other | No SEC fact | Lookahead rate | Other rate | Restated periods |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| AA | 263 | 212 | 9 | 0 | 0 | 42 | 183 | 3.4% | 16.0% | 24 |
| AAPL | 629 | 550 | 12 | 0 | 47 | 20 | 184 | 1.9% | 3.2% | 34 |
| ADM | 473 | 435 | 8 | 0 | 0 | 30 | 318 | 1.7% | 6.3% | 21 |
| AGM | 296 | 283 | 8 | 2 | 0 | 3 | 513 | 2.7% | 1.0% | 19 |
| ANF | 582 | 548 | 25 | 0 | 0 | 9 | 230 | 4.3% | 1.6% | 52 |
| AR | 417 | 257 | 15 | 0 | 0 | 145 | 157 | 3.6% | 34.8% | 39 |
| ATI | 567 | 497 | 22 | 0 | 0 | 48 | 205 | 3.9% | 8.5% | 27 |
| BFI | 166 | 125 | 1 | 0 | 1 | 39 | 107 | 0.6% | 23.5% | 16 |
| BG | 102 | 88 | 6 | 0 | 0 | 8 | 684 | 5.9% | 7.8% | 6 |
| BLK | 66 | 62 | 0 | 0 | 0 | 4 | 740 | 0.0% | 6.1% | 0 |
| CAH | 591 | 570 | 18 | 0 | 0 | 3 | 211 | 3.0% | 0.5% | 38 |
| CBL | 116 | 93 | 1 | 0 | 0 | 22 | 109 | 0.9% | 19.0% | 5 |
| CHK | 98 | 90 | 0 | 0 | 0 | 8 | 63 | 0.0% | 8.2% | 0 |
| CIEN | 523 | 517 | 0 | 0 | 0 | 6 | 258 | 0.0% | 1.1% | 0 |
| CNC | 534 | 422 | 22 | 0 | 25 | 65 | 264 | 4.1% | 12.2% | 57 |
| CNX | 476 | 398 | 7 | 0 | 0 | 71 | 334 | 1.5% | 14.9% | 99 |
| CTRA | 456 | 384 | 17 | 0 | 8 | 47 | 332 | 3.7% | 10.3% | 34 |
| DXCM | 485 | 424 | 23 | 0 | 17 | 21 | 279 | 4.7% | 4.3% | 38 |
| EBAY | 635 | 557 | 62 | 0 | 0 | 16 | 167 | 9.8% | 2.5% | 100 |
| ECHO | 521 | 425 | 31 | 0 | 0 | 65 | 256 | 5.9% | 12.5% | 89 |
| EQ | 221 | 212 | 0 | 0 | 0 | 9 | 139 | 0.0% | 4.1% | 0 |
| EQIX | 511 | 492 | 13 | 0 | 0 | 6 | 263 | 2.5% | 1.2% | 46 |
| ES | 491 | 401 | 4 | 0 | 0 | 86 | 304 | 0.8% | 17.5% | 20 |
| EVRG | 251 | 201 | 7 | 0 | 0 | 43 | 126 | 2.8% | 17.1% | 22 |
| FBIN | 484 | 417 | 32 | 0 | 0 | 35 | 158 | 6.6% | 7.2% | 55 |
| FG | 96 | 75 | 6 | 0 | 0 | 15 | 84 | 6.2% | 15.6% | 7 |
| FOXA | 209 | 177 | 5 | 0 | 0 | 27 | 142 | 2.4% | 12.9% | 5 |
| GO | 262 | 256 | 0 | 0 | 0 | 6 | 71 | 0.0% | 2.3% | 0 |
| GWW | 646 | 624 | 0 | 0 | 0 | 22 | 157 | 0.0% | 3.4% | 28 |
| IDXX | 601 | 567 | 1 | 0 | 16 | 17 | 194 | 0.2% | 2.8% | 16 |
| INGR | 605 | 521 | 22 | 0 | 0 | 62 | 192 | 3.6% | 10.2% | 42 |
| IP | 499 | 407 | 24 | 0 | 0 | 68 | 273 | 4.8% | 13.6% | 77 |
| KMB | 561 | 514 | 25 | 0 | 0 | 22 | 231 | 4.5% | 3.9% | 68 |
| KVUE | 112 | 111 | 0 | 0 | 0 | 1 | 33 | 0.0% | 0.9% | 1 |
| KW | 387 | 287 | 6 | 0 | 1 | 93 | 397 | 1.6% | 24.0% | 45 |
| ML | 126 | 78 | 4 | 0 | 1 | 43 | 61 | 3.2% | 34.1% | 23 |
| MOS | 573 | 561 | 1 | 0 | 0 | 11 | 237 | 0.2% | 1.9% | 4 |
| NFLX | 654 | 541 | 2 | 0 | 72 | 39 | 126 | 0.3% | 6.0% | 27 |
| NG | 362 | 245 | 0 | 0 | 0 | 117 | 306 | 0.0% | 32.3% | 12 |
| NRG | 471 | 390 | 37 | 0 | 0 | 44 | 336 | 7.9% | 9.3% | 78 |
| OC | 533 | 457 | 4 | 0 | 0 | 72 | 268 | 0.8% | 13.5% | 23 |
| OM | 215 | 205 | 4 | 0 | 0 | 6 | 64 | 1.9% | 2.8% | 5 |
| OMC | 562 | 531 | 4 | 0 | 0 | 27 | 247 | 0.7% | 4.8% | 13 |
| OTIS | 190 | 184 | 2 | 0 | 0 | 4 | 104 | 1.1% | 2.1% | 2 |
| PRU | 441 | 367 | 27 | 0 | 1 | 46 | 362 | 6.1% | 10.4% | 57 |
| PXD | 302 | 265 | 2 | 0 | 0 | 35 | 397 | 0.7% | 11.6% | 24 |
| RCA | 224 | 146 | 0 | 0 | 0 | 78 | 252 | 0.0% | 34.8% | 34 |
| RJF | 425 | 320 | 8 | 0 | 0 | 97 | 387 | 1.9% | 22.8% | 11 |
| RSG | 566 | 527 | 0 | 0 | 0 | 39 | 243 | 0.0% | 6.9% | 2 |
| STI | 70 | 51 | 3 | 0 | 0 | 16 | 37 | 4.3% | 22.9% | 9 |
| TPR | 619 | 611 | 4 | 0 | 0 | 4 | 176 | 0.7% | 0.7% | 7 |
| TW | 226 | 222 | 0 | 0 | 0 | 4 | 103 | 0.0% | 1.8% | 15 |
| TWTR | 239 | 226 | 0 | 0 | 0 | 13 | 150 | 0.0% | 5.4% | 0 |
| VLO | 498 | 489 | 1 | 0 | 0 | 8 | 291 | 0.2% | 1.6% | 14 |
| VRSK | 470 | 447 | 23 | 0 | 0 | 0 | 259 | 4.9% | 0.0% | 23 |
| VZ | 441 | 390 | 20 | 0 | 0 | 31 | 372 | 4.5% | 7.0% | 54 |
| WAB | 603 | 584 | 1 | 0 | 10 | 8 | 192 | 0.2% | 1.3% | 25 |
| WELL | 409 | 293 | 19 | 0 | 0 | 97 | 403 | 4.7% | 23.7% | 34 |
| WH | 264 | 244 | 0 | 0 | 0 | 20 | 114 | 0.0% | 7.6% | 7 |
| WHR | 618 | 510 | 11 | 0 | 0 | 97 | 175 | 1.8% | 15.7% | 55 |

## Examples: LOOKAHEAD_RISK (most days early first)

| Symbol | Item | Freq | Period | Period end | Lake filing date | FMP | SEC original (filed, form) | SEC value FMP matches (filed, form) | Days early |
|---|---|---|---|---|---|---:|---|---|---:|
| WELL | net_income | annual | FY 2021 | 2021-12-31 | 2022-02-16 | 336,138,000 | 374,479,000 (2022-02-16, 10-K) | 336,138,000 (2026-04-10, DEF 14A) | 1514 |
| FOXA | net_income | annual | FY 2022 | 2022-06-30 | 2022-08-12 | 1,205,000,000 | 1,233,000,000 (2022-08-12, 10-K) | 1,205,000,000 (2026-09-17, DEF 14A) | 1497 |
| WELL | net_income | annual | FY 2022 | 2022-12-31 | 2023-02-21 | 141,214,000 | 160,568,000 (2023-02-21, 10-K) | 141,214,000 (2026-04-10, DEF 14A) | 1144 |
| FOXA | net_income | annual | FY 2023 | 2023-06-30 | 2023-08-11 | 1,239,000,000 | 1,253,000,000 (2023-08-11, 10-K) | 1,239,000,000 (2026-09-17, DEF 14A) | 1133 |
| WELL | revenue | annual | FY 2010 | 2010-12-31 | 2011-02-25 | 571,326,000 | 680,530,000 (2011-03-24, 10-K/A) | 569,371,000 (2013-11-05, 8-K) | 984 |
| ECHO | net_income | annual | FY 2023 | 2023-12-31 | 2023-12-31 | -1,702,057,000 | -1,634,824,000 (2024-02-29, 10-K) | -1,702,057,000 (2026-03-02, 10-K) | 792 |
| WELL | net_income | annual | FY 2023 | 2023-12-31 | 2024-02-15 | 340,094,000 | 358,139,000 (2024-02-15, 10-K) | 340,094,000 (2026-04-10, DEF 14A) | 785 |
| FOXA | net_income | annual | FY 2024 | 2024-06-30 | 2024-08-08 | 1,501,000,000 | 1,554,000,000 (2024-08-08, 10-K) | 1,501,000,000 (2026-09-17, DEF 14A) | 770 |
| EBAY | revenue | annual | FY 2019 | 2019-12-31 | 2020-01-31 | 7,429,000,000 | 10,800,000,000 (2020-01-31, 10-K) | 7,429,000,000 (2022-02-24, 10-K) | 755 |
| EBAY | gross_profit | annual | FY 2019 | 2019-12-31 | 2020-01-31 | 5,844,000,000 | 8,292,000,000 (2020-01-31, 10-K) | 5,844,000,000 (2022-02-24, 10-K) | 755 |
| EBAY | operating_income | annual | FY 2019 | 2019-12-31 | 2020-01-31 | 1,770,000,000 | 2,321,000,000 (2020-01-31, 10-K) | 1,770,000,000 (2022-02-24, 10-K) | 755 |
| AAPL | operating_cash_flow | annual | FY 2016 | 2016-09-24 | 2016-10-26 | 66,231,000,000 | 65,824,000,000 (2016-10-26, 10-K) | 66,231,000,000 (2018-11-05, 10-K) | 740 |
| CTRA | operating_income | annual | FY 2015 | 2015-12-31 | 2016-02-22 | -88,914,000 | -90,362,000 (2016-02-22, 10-K) | -88,914,000 (2018-03-01, 10-K) | 738 |
| EBAY | revenue | annual | FY 2018 | 2018-12-31 | 2019-01-30 | 8,650,000,000 | 10,746,000,000 (2019-01-30, 10-K) | 8,650,000,000 (2021-02-04, 10-K) | 736 |
| EBAY | gross_profit | annual | FY 2018 | 2018-12-31 | 2019-01-30 | 6,627,000,000 | 8,364,000,000 (2019-01-30, 10-K) | 6,627,000,000 (2021-02-04, 10-K) | 736 |
| EBAY | operating_income | annual | FY 2018 | 2018-12-31 | 2019-01-30 | 1,752,000,000 | 2,222,000,000 (2019-01-30, 10-K) | 1,752,000,000 (2021-02-04, 10-K) | 736 |
| ANF | operating_income | annual | FY 2010 | 2011-01-31 | 2011-03-29 | 237,180,000 | 231,932,000 (2011-03-29, 10-K) | 237,180,000 (2013-04-02, 10-K) | 735 |
| ANF | net_income | annual | FY 2010 | 2011-01-31 | 2011-03-29 | 155,709,000 | 150,283,000 (2011-03-29, 10-K) | 155,709,000 (2013-04-02, 10-K) | 735 |
| ANF | eps_diluted | annual | FY 2010 | 2011-01-31 | 2011-03-29 | 1.73 | 1.67 (2011-03-29, 10-K) | 1.73 (2013-04-02, 10-K) | 735 |
| ANF | net_income | annual | FY 2021 | 2022-01-29 | 2022-03-28 | 263,010,000 | 270,066,000 (2022-03-28, 10-K) | 263,010,000 (2024-04-01, 10-K) | 735 |
| ECHO | revenue | annual | FY 2021 | 2021-12-31 | 2022-02-24 | 19,818,678,000 | 1,985,720,000 (2022-02-24, 10-K) | 19,818,678,000 (2024-02-29, 10-K) | 735 |
| ECHO | operating_income | annual | FY 2021 | 2021-12-31 | 2022-02-24 | 3,422,404,000 | 217,010,000 (2022-02-24, 10-K) | 3,422,404,000 (2024-02-29, 10-K) | 735 |
| EQIX | eps_diluted | annual | FY 2011 | 2011-12-31 | 2012-02-24 | 1.74 | 1.72 (2012-02-24, 10-K) | 1.74 (2014-02-28, 10-K) | 735 |
| VRSK | revenue | annual | FY 2020 | 2020-12-31 | 2021-02-23 | 2,269,400,000 | 2,784,600,000 (2021-02-23, 10-K) | 2,269,400,000 (2023-02-28, 10-K) | 735 |
| VRSK | operating_income | annual | FY 2020 | 2020-12-31 | 2021-02-23 | 956,300,000 | 1,038,100,000 (2021-02-23, 10-K) | 956,300,000 (2023-02-28, 10-K) | 735 |
| ATI | operating_income | annual | FY 2016 | 2016-12-31 | 2017-02-24 | -541,800,000 | -612,400,000 (2017-02-24, 10-K) | -541,800,000 (2019-02-28, 10-K) | 734 |
| CAH | gross_profit | annual | FY 2022 | 2022-06-30 | 2022-08-11 | 6,484,000,000 | 6,545,000,000 (2022-08-11, 10-K) | 6,484,000,000 (2024-08-14, 10-K) | 734 |
| CAH | operating_income | annual | FY 2022 | 2022-06-30 | 2022-08-11 | -607,000,000 | -596,000,000 (2022-08-11, 10-K) | -607,000,000 (2024-08-14, 10-K) | 734 |
| CAH | net_income | annual | FY 2022 | 2022-06-30 | 2022-08-11 | -938,000,000 | -933,000,000 (2022-08-11, 10-K) | -938,000,000 (2024-08-14, 10-K) | 734 |
| CNC | net_income | annual | FY 2012 | 2012-12-31 | 2013-02-19 | 2,000,000 | 1,859,000 (2013-02-19, 10-K) | 2,000,000 (2015-02-23, 10-K) | 734 |
| DXCM | revenue | annual | FY 2012 | 2012-12-31 | 2013-02-21 | 99,900,000 | 93,000,000 (2013-02-21, 10-K) | 99,900,000 (2015-02-25, 10-K) | 734 |
| FBIN | revenue | annual | FY 2020 | 2020-12-31 | 2021-02-24 | 3,621,300,000 | 6,090,300,000 (2021-02-24, 10-K) | 3,621,300,000 (2023-02-28, 10-K) | 734 |
| FBIN | operating_income | annual | FY 2020 | 2020-12-31 | 2021-02-24 | 567,700,000 | 801,400,000 (2021-02-24, 10-K) | 567,700,000 (2023-02-28, 10-K) | 734 |
| PRU | net_income | annual | FY 2011 | 2011-12-31 | 2012-02-24 | 3,632,000,000 | 3,666,000,000 (2012-02-24, 10-K) | 3,632,000,000 (2014-02-27, 10-K) | 734 |
| PRU | net_income | annual | FY 2021 | 2021-12-31 | 2022-02-17 | 8,868,000,000 | 7,724,000,000 (2022-02-17, 10-K) | 8,868,000,000 (2024-02-21, 10-K) | 734 |
| RJF | operating_cash_flow | annual | FY 2017 | 2017-09-30 | 2017-11-22 | -125,000,000 | 1,305,936,000 (2017-11-22, 10-K) | -125,000,000 (2019-11-26, 10-K) | 734 |
| EQIX | operating_income | annual | FY 2010 | 2010-12-31 | 2011-02-25 | 193,604,000 | 194,711,000 (2011-02-25, 10-K) | 193,604,000 (2013-02-26, 10-K) | 732 |
| ATI | net_income | annual | FY 2019 | 2019-12-31 | 2020-02-25 | 252,500,000 | 257,600,000 (2020-02-25, 10-K) | 252,500,000 (2022-02-25, 10-K) | 731 |
| ATI | eps_diluted | annual | FY 2019 | 2019-12-31 | 2020-02-25 | 1.81 | 1.85 (2020-02-25, 10-K) | 1.81 (2022-02-25, 10-K) | 731 |
| CNC | revenue | annual | FY 2011 | 2011-12-31 | 2012-02-21 | 5,211,477,000 | 5,340,582,000 (2012-02-21, 10-K) | 5,211,477,000 (2014-02-21, 10-K) | 731 |
| CNC | operating_income | annual | FY 2011 | 2011-12-31 | 2012-02-21 | 203,803,000 | 190,324,000 (2012-02-21, 10-K) | 203,803,000 (2014-02-21, 10-K) | 731 |
| EBAY | revenue | annual | FY 2013 | 2013-12-31 | 2014-01-31 | 8,257,000,000 | 16,047,000,000 (2014-01-31, 10-K) | 8,257,000,000 (2016-02-01, 10-K) | 731 |
| EBAY | gross_profit | annual | FY 2013 | 2013-12-31 | 2014-01-31 | 6,765,000,000 | 11,011,000,000 (2014-01-31, 10-K) | 6,765,000,000 (2016-02-01, 10-K) | 731 |
| EBAY | operating_income | annual | FY 2013 | 2013-12-31 | 2014-01-31 | 2,454,000,000 | 3,371,000,000 (2014-01-31, 10-K) | 2,454,000,000 (2016-02-01, 10-K) | 731 |
| NRG | revenue | annual | FY 2015 | 2015-12-31 | 2016-02-29 | 12,328,000,000 | 14,674,000,000 (2016-02-29, 10-K) | 12,328,000,000 (2018-03-01, 10-K) | 731 |
| IP | revenue | annual | FY 2012 | 2012-12-31 | 2013-02-26 | 21,852,000,000 | 27,833,000,000 (2013-02-26, 10-K) | 21,852,000,000 (2015-02-26, 10-K) | 730 |
| IP | revenue | annual | FY 2019 | 2019-12-31 | 2020-02-19 | 18,317,000,000 | 22,376,000,000 (2020-02-19, 10-K) | 18,317,000,000 (2022-02-18, 10-K) | 730 |
| NRG | revenue | annual | FY 2016 | 2016-12-31 | 2017-02-28 | 8,915,000,000 | 12,351,000,000 (2017-02-28, 10-K) | 8,915,000,000 (2019-02-28, 10-K) | 730 |
| NRG | operating_income | annual | FY 2016 | 2016-12-31 | 2017-02-28 | 33,000,000 | 527,000,000 (2017-02-28, 10-K) | 33,000,000 (2019-02-28, 10-K) | 730 |
| KMB | gross_profit | annual | FY 2016 | 2016-12-31 | 2017-02-08 | 6,691,000,000 | 6,651,000,000 (2017-02-08, 10-K) | 6,691,000,000 (2019-02-07, 10-K) | 729 |
| KMB | operating_income | annual | FY 2016 | 2016-12-31 | 2017-02-08 | 3,383,000,000 | 3,317,000,000 (2017-02-08, 10-K) | 3,383,000,000 (2019-02-07, 10-K) | 729 |
| ADM | gross_profit | annual | FY 2015 | 2015-12-31 | 2016-02-19 | 3,966,000,000 | 4,020,000,000 (2016-02-19, 10-K) | 3,966,000,000 (2018-02-16, 10-K) | 728 |
| AR | operating_income | annual | FY 2022 | 2022-12-31 | 2023-02-15 | 2,539,342,000 | 2,573,905,000 (2023-02-15, 10-K) | 2,539,342,000 (2025-02-12, 10-K) | 728 |
| AR | eps_diluted | annual | FY 2022 | 2022-12-31 | 2023-02-15 | 5.69 | 5.78 (2023-02-15, 10-K) | 5.69 (2025-02-12, 10-K) | 728 |
| CNC | capex | annual | FY 2010 | 2010-12-31 | 2011-02-22 | -118,556,000 | 63,304,000 (2011-02-22, 10-K) | 118,556,000 (2013-02-19, 10-K) | 728 |
| FBIN | revenue | annual | FY 2012 | 2012-12-31 | 2013-02-27 | 3,134,800,000 | 3,591,100,000 (2013-02-27, 10-K) | 3,134,800,000 (2015-02-25, 10-K) | 728 |
| FBIN | operating_income | annual | FY 2012 | 2012-12-31 | 2013-02-27 | 143,200,000 | 161,700,000 (2013-02-27, 10-K) | 143,200,000 (2015-02-25, 10-K) | 728 |
| IP | revenue | annual | FY 2015 | 2015-12-31 | 2016-02-25 | 20,675,000,000 | 22,365,000,000 (2016-02-25, 10-K) | 20,675,000,000 (2018-02-22, 10-K) | 728 |
| PRU | net_income | annual | FY 2010 | 2010-12-31 | 2011-02-25 | 3,001,000,000 | 3,195,000,000 (2011-02-25, 10-K) | 3,001,000,000 (2013-02-22, 10-K) | 728 |
| RJF | eps_diluted | annual | FY 2019 | 2019-09-30 | 2019-11-26 | 4.78 | 7.17 (2019-11-26, 10-K) | 4.78 (2021-11-23, 10-K) | 728 |

## Examples: DEFINITION_OTHER

| Symbol | Item | Freq | Period | Period end | FMP | SEC original (tag) | SEC latest |
|---|---|---|---|---|---:|---|---:|
| AAPL | revenue | annual | FY 2009 | 2009-09-26 | 42,603,000,000 | 36,537,000,000 (salesrevenuenet) | 42,905,000,000 |
| AAPL | gross_profit | annual | FY 2009 | 2009-09-26 | 16,852,000,000 | 13,140,000,000 (grossprofit) | 17,222,000,000 |
| AAPL | operating_income | annual | FY 2009 | 2009-09-26 | 11,370,000,000 | 7,658,000,000 (operatingincomeloss) | 11,740,000,000 |
| AAPL | eps_diluted | annual | FY 2009 | 2009-09-26 | 0.32 | 6.29 (earningspersharediluted) | 9.08 |
| AAPL | eps_diluted | quarter | Q4 2010 | 2010-09-25 | 0.17 | 4.64 (earningspersharediluted) | 4.64 |
| AAPL | revenue | quarter | Q4 2012 | 2012-09-29 | 37,472,000,000 | 35,966,000,000 (salesrevenuenet) | 35,966,000,000 |
| AAPL | gross_profit | quarter | Q4 2012 | 2012-09-29 | 13,871,000,000 | 14,401,000,000 (grossprofit) | 14,401,000,000 |
| AAPL | net_income | quarter | Q4 2012 | 2012-09-29 | 7,512,000,000 | 8,223,000,000 (netincomeloss) | 8,223,000,000 |
| AAPL | eps_diluted | quarter | Q3 2013 | 2013-06-29 | 0.27 | 7.47 (earningspersharediluted) | 1.07 |
| AAPL | eps_diluted | quarter | Q4 2013 | 2013-09-28 | 0.3 | 8.26 (earningspersharediluted) | 1.18 |
| AAPL | eps_diluted | quarter | Q2 2014 | 2014-03-29 | 0.42 | 11.62 (earningspersharediluted) | 1.66 |
| AAPL | eps_diluted | quarter | Q4 2014 | 2014-09-27 | 0.35 | 1.42 (earningspersharediluted) | 1.42 |
| AAPL | eps_diluted | quarter | Q2 2016 | 2016-03-26 | 0.47 | 1.9 (earningspersharediluted) | 1.9 |
| AAPL | eps_diluted | quarter | Q3 2016 | 2016-06-25 | 0.36 | 1.42 (earningspersharediluted) | 1.42 |
| AAPL | capex | annual | FY 2015 | 2015-09-26 | -11,488,000,000 | 11,247,000,000 (paymentstoacquirepropertyplantandequipment) | 11,247,000,000 |
| AAPL | capex | annual | FY 2016 | 2016-09-24 | -13,548,000,000 | 12,734,000,000 (paymentstoacquirepropertyplantandequipment) | 12,734,000,000 |
| AAPL | capex | annual | FY 2017 | 2017-09-30 | -12,795,000,000 | 12,451,000,000 (paymentstoacquirepropertyplantandequipment) | 12,451,000,000 |
| AAPL | capex | quarter | Q1 2015 | 2014-12-27 | -3,265,000,000 | 3,217,000,000 (paymentstoacquirepropertyplantandequipment) | 3,217,000,000 |
| AAPL | capex | quarter | Q1 2016 | 2015-12-26 | -4,006,000,000 | 3,612,000,000 (paymentstoacquirepropertyplantandequipment) | 3,612,000,000 |
| AAPL | capex | quarter | Q1 2017 | 2016-12-31 | -3,420,000,000 | 3,334,000,000 (paymentstoacquirepropertyplantandequipment) | 3,334,000,000 |
| NG | operating_income | annual | FY 2013 | 2013-11-30 | -26,154,595 | -55,776,000 (operatingincomeloss) | -55,776,000 |
| NG | net_income | annual | FY 2013 | 2013-11-30 | -60,731,923 | -62,760,000 (netincomeloss) | -62,760,000 |
| NG | operating_income | annual | FY 2014 | 2014-11-30 | -21,243,658 | -38,008,000 (operatingincomeloss) | -38,008,000 |
| NG | net_income | annual | FY 2014 | 2014-11-30 | -38,947,028 | -40,484,000 (netincomeloss) | -40,484,000 |
| NG | operating_income | annual | FY 2015 | 2015-11-30 | -19,207,516 | -31,696,000 (operatingincomeloss) | -31,696,000 |
| NG | net_income | annual | FY 2015 | 2015-11-30 | -30,250,323 | -31,952,000 (netincomeloss) | -31,952,000 |
| NG | operating_income | annual | FY 2016 | 2016-11-30 | -19,931,710 | -30,147,000 (operatingincomeloss) | -28,998,000 |
| NG | net_income | annual | FY 2016 | 2016-11-30 | -33,431,224 | -33,846,000 (netincomeloss) | -33,846,000 |
| NG | operating_income | annual | FY 2017 | 2017-11-30 | -21,032,164 | -33,697,000 (operatingincomeloss) | -32,021,000 |
| NG | net_income | annual | FY 2017 | 2017-11-30 | -39,447,694 | -39,016,000 (netincomeloss) | -39,016,000 |

## Limits

- Periods are matched by dates; a fact whose end is more than 7 days from FMP's period end is not compared.
- FMP's Q4 rows and discrete Q2/Q3 cash-flow quarters are usually derived (SEC files the year and year-to-date figures), so they mostly land in NO_SEC_FACT.
- A tag a filer used for a sub-total can make an original look different (DEFINITION_OTHER) or, rarely, look restated; the examples carry the tag so a person can check.
- Only us-gaap facts in the reporting currency are read; IFRS filers show as NO_SEC_FACT.
- FMP stamps a company's CURRENT CIK on every row. Where a company re-registered (a new holding company or domicile, e.g. BlackRock 2024, Bunge 2023), periods filed under the predecessor CIK show as NO_SEC_FACT, and the successor's comparatives as NO_SEC_ORIGINAL; see the per-company table.
