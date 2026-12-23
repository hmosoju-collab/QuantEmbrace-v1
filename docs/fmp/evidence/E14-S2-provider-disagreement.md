# E14-S2 — Standing provider-disagreement report

Generated 2026-12-22T20:03:06+00:00 by `scripts/backtest/fmp_disagreement_report.py`. Rerun it after any source report is regenerated; it reads their JSON and writes only this page.

Policy (docs/fmp/07 §5): a disagreement between a primary source and FMP is recorded here. It never changes the primary. Resolving one is a person's decision, made as a new ledger, calendar or build version, never as an edit.

| Comparison | Status | Report generated | Compared | Disagreements | By kind |
|---|---|---|---:|---:|---|
| NSE daily close: FMP eod-bulk vs Bhavcopy lake | DISAGREES | 2026-12-22T20:01:14+00:00 | 1989 | 39 | {"fmp_adjusted_for_later_split": 16, "simple_factor_no_fmp_split_record": 16, "unexplained": 7} |
| NSE corporate actions: FMP splits/dividends vs ledger nse-ca-v1 | FAIL | 2026-12-22T19:00:49Z | 158 | 586 | {"DATE_MISMATCH": 1, "FMP_ONLY": 566, "LEDGER_ONLY": 13, "RATIO_MISMATCH": 6} |
| US daily prices: FMP eod_full vs Yahoo-sourced lake | gate FAIL | 2026-12-22T18:31:39+00:00 | 515225 | 11 | {"below_both_rules": 2, "below_strict_rule": 11} |

## NSE daily close: FMP eod-bulk vs Bhavcopy lake

From `docs/fmp/evidence/E10-S2-nse-eod-crosscheck.json`, generated 2026-12-22T20:01:14+00:00. Verdict **DISAGREES** under: a date is CORROBORATED when >= 99% of matched symbol-dates agree within 0.1%; the cross-check is CORROBORATED when every NSE session date in the ingest is. Evidence covers 1 date(s): 2026-06-15.

Matched symbol-dates (corrected root) 1989; within 0.1% 0.980392; legacy root DISAGREES (0.980392). Disagreements 39 by kind {'fmp_adjusted_for_later_split': 16, 'simple_factor_no_fmp_split_record': 16, 'unexplained': 7}.

Session dates: 1 requested; not agreeing with calendar v1: none.

| Symbol | Date | Kind | FMP | Ours | Diff |
|---|---|---|---:|---:|---:|
| CCAVENUE | 2026-06-15 | fmp_adjusted_for_later_split | 137.9 | 13.79 | 9.0 |
| MITTAL | 2026-06-15 | fmp_adjusted_for_later_split | 10.4 | 1.04 | 9.0 |
| KOTYARK | 2026-06-15 | fmp_adjusted_for_later_split | 37.15 | 408.7 | -0.909102 |
| JSWDULUX | 2026-06-15 | simple_factor_no_fmp_split_record | 324.26 | 3242.6 | -0.9 |
| TEMBO | 2026-06-15 | simple_factor_no_fmp_split_record | 56.8 | 567.8 | -0.899965 |
| MWL | 2026-06-15 | unexplained | 37.94 | 377.0 | -0.899363 |
| ZFCVINDIA | 2026-06-15 | fmp_adjusted_for_later_split | 2515.33 | 15092.0 | -0.833334 |
| KRISHANA | 2026-06-15 | simple_factor_no_fmp_split_record | 135.31 | 676.55 | -0.8 |
| INTERARCH | 2026-06-15 | simple_factor_no_fmp_split_record | 366.74 | 1833.7 | -0.8 |
| SPAL | 2026-06-15 | simple_factor_no_fmp_split_record | 173.57 | 867.85 | -0.8 |
| JLHL | 2026-06-15 | simple_factor_no_fmp_split_record | 265.2 | 1326.0 | -0.8 |
| KAPSTON | 2026-06-15 | simple_factor_no_fmp_split_record | 68.9 | 344.5 | -0.8 |
| KMEW | 2026-06-15 | simple_factor_no_fmp_split_record | 394.56 | 1972.8 | -0.8 |
| MBAPL | 2026-06-15 | simple_factor_no_fmp_split_record | 113.33 | 566.65 | -0.8 |
| BANSALWIRE | 2026-06-15 | simple_factor_no_fmp_split_record | 62.69 | 313.45 | -0.8 |
| GOODLUCK | 2026-06-15 | fmp_adjusted_for_later_split | 441.4 | 1324.2 | -0.666667 |
| PASHUPATI | 2026-06-15 | fmp_adjusted_for_later_split | 34.94 | 87.36 | -0.600046 |
| VGL | 2026-06-15 | simple_factor_no_fmp_split_record | 30.01 | 75.03 | -0.600027 |
| POCL | 2026-06-15 | simple_factor_no_fmp_split_record | 514.24 | 1285.6 | -0.6 |
| KIRLPNU | 2026-06-15 | simple_factor_no_fmp_split_record | 814.6 | 1629.2 | -0.5 |
| MOLDTECH | 2026-06-15 | fmp_adjusted_for_later_split | 63.12 | 126.24 | -0.5 |
| TECHM | 2026-06-15 | fmp_adjusted_for_later_split | 712.8 | 1425.6 | -0.5 |
| MOLDTKPAC | 2026-06-15 | fmp_adjusted_for_later_split | 347.9 | 695.8 | -0.5 |
| CONCORDBIO | 2026-06-15 | fmp_adjusted_for_later_split | 690.1 | 1380.2 | -0.5 |
| NARMADA | 2026-06-15 | simple_factor_no_fmp_split_record | 18.55 | 37.1 | -0.5 |
| TDPOWERSYS | 2026-06-15 | simple_factor_no_fmp_split_record | 598.3 | 1196.6 | -0.5 |
| PGIL | 2026-06-15 | fmp_adjusted_for_later_split | 847.45 | 1694.9 | -0.5 |
| CHOICEIN | 2026-06-15 | fmp_adjusted_for_later_split | 351.13 | 702.25 | -0.499993 |
| BLSE | 2026-06-15 | simple_factor_no_fmp_split_record | 117.13 | 234.25 | -0.499979 |
| GENESYS | 2026-06-15 | unexplained | 215.22 | 315.3 | -0.317412 |
| HARDWYN | 2026-06-15 | fmp_adjusted_for_later_split | 17.12 | 23.97 | -0.285774 |
| GOLDIAM | 2026-06-15 | fmp_adjusted_for_later_split | 351.75 | 469.0 | -0.25 |
| BRIGADE | 2026-06-15 | fmp_adjusted_for_later_split | 513.08 | 684.1 | -0.249993 |
| GANGAFORGE | 2026-06-15 | unexplained | 2.04 | 2.57 | -0.206226 |
| OLAELEC | 2026-06-15 | fmp_adjusted_for_later_split | 43.34 | 44.12 | -0.017679 |
| BFUTILITIE | 2026-06-15 | unexplained | 611.4 | 613.75 | -0.003829 |
| BAJEL | 2026-06-15 | unexplained | 199.1 | 199.49 | -0.001955 |
| BLAL | 2026-06-15 | unexplained | 184.55 | 184.19 | 0.001955 |
| GRAUWEIL | 2026-06-15 | unexplained | 77.0 | 77.09 | -0.001167 |

(39 in all, largest first; the source JSON has every one.)

## NSE corporate actions: FMP splits/dividends vs ledger nse-ca-v1

From `docs/fmp/evidence/E12-S3-reconciliation.json`, generated 2026-12-22T19:00:49Z. Gate **FAIL** under: Of the compared ledger events with confidence HIGH, at least 90% are matched: FMP has, for the same instrument and ex-date, a share-count row whose price_factor is within 2.5% of the ledger's snapped_ratio (or same-day rows whose factors multiply to it). (threshold 0.9).

Summary: {"by_kind": {"DATE_MISMATCH": 1, "FMP_ONLY": 566, "LEDGER_ONLY": 13, "MATCH": 138, "RATIO_MISMATCH": 6}, "compared": 158, "compared_high": 148, "compared_medium": 10, "fmp_only": 566, "fmp_only_detectable": 360, "fmp_rows": 1798, "fmp_share_count_rows": 1796, "fmp_share_count_rows_in_window": 711, "instruments_requested": 2275, "ledger_events": 249, "ledger_events_in_window": 249, "match_rate_high": 0.8784, "match_rate_medium": 0.8, "matched_high": 130, "matched_medium": 8, "not_compared": {"the instrument has no FMP symbol": 91}, "requested_fmp_symbols": 2275, "window": ["2019-08-26", "2026-09-30"]}.

Disagreements 586 by kind {'FMP_ONLY': 566, 'LEDGER_ONLY': 13, 'RATIO_MISMATCH': 6, 'DATE_MISMATCH': 1}.

| Symbol | Ex-date | Kind | Ledger | FMP | Note |
|---|---|---|---|---|---|
| AJMERA | 2026-01-14 | DATE_MISMATCH | SPLIT_OR_BONUS price ratio 0.2 (HIGH) | SPLIT_OR_BONUS 5:1, factor 0.2 on 2026-01-15 | FMP's date is +1 calendar day(s) from the ledger's |
| 360ONE | 2023-03-02 | RATIO_MISMATCH | SPLIT_OR_BONUS price ratio 0.25 (HIGH) | SPLIT_OR_BONUS 2:1, factor 0.5 on 2023-03-02 | same ex-date, factors differ by more than 2.5% |
| BAJFINANCE | 2025-06-16 | RATIO_MISMATCH | SPLIT_OR_BONUS price ratio 0.1 (HIGH) | SPLIT_OR_BONUS 2:1, factor 0.5 on 2025-06-16 | same ex-date, factors differ by more than 2.5% |
| BASML | 2021-09-08 | RATIO_MISMATCH | SPLIT_OR_BONUS price ratio 0.666667 (HIGH) | SPLIT_OR_BONUS 31:20, factor 0.645161 on 2021-09-08 | same ex-date, factors differ by more than 2.5% |
| HARDWYN | 2024-12-27 | RATIO_MISMATCH | SPLIT_OR_BONUS price ratio 0.666667 (HIGH) | SPLIT_OR_BONUS 7:5, factor 0.714286 on 2024-12-27 | same ex-date, factors differ by more than 2.5% |
| LINC | 2024-12-20 | RATIO_MISMATCH | SPLIT_OR_BONUS price ratio 0.25 (HIGH) | SPLIT_OR_BONUS 2:1, factor 0.5 on 2024-12-20 | same ex-date, factors differ by more than 2.5% |
| NAZARA | 2025-09-26 | RATIO_MISMATCH | SPLIT_OR_BONUS price ratio 0.25 (MEDIUM) | SPLIT_OR_BONUS 2:1, factor 0.5 on 2025-09-26 | same ex-date, factors differ by more than 2.5% |
| ABFRL | 2025-05-22 | LEDGER_ONLY | SPLIT_OR_BONUS price ratio 0.333333 (HIGH) |  | no FMP share-count row for this instrument within 5 days |
| ABINFRA | 2025-10-17 | LEDGER_ONLY | SPLIT_OR_BONUS price ratio 0.1 (HIGH) |  | no FMP share-count row for this instrument within 5 days |
| AGIIL | 2025-02-07 | LEDGER_ONLY | SPLIT_OR_BONUS price ratio 0.5 (HIGH) |  | no FMP share-count row for this instrument within 5 days |
| ANUHPHR | 2025-07-15 | LEDGER_ONLY | SPLIT_OR_BONUS price ratio 0.5 (HIGH) |  | no FMP share-count row for this instrument within 5 days |
| FISCHER | 2025-09-12 | LEDGER_ONLY | SPLIT_OR_BONUS price ratio 0.1 (HIGH) |  | no FMP share-count row for this instrument within 5 days |
| FMCGIETF | 2024-05-10 | LEDGER_ONLY | SPLIT_OR_BONUS price ratio 0.1 (HIGH) |  | no FMP share-count row for this instrument within 5 days |
| HDFCAMC | 2025-11-26 | LEDGER_ONLY | SPLIT_OR_BONUS price ratio 0.5 (MEDIUM) |  | no FMP share-count row for this instrument within 5 days |
| M&MFIN | 2020-07-22 | LEDGER_ONLY | SPLIT_OR_BONUS price ratio 0.666667 (HIGH) |  | no FMP share-count row for this instrument within 5 days |
| MONEYBOXX | 2025-12-15 | LEDGER_ONLY | SPLIT_OR_BONUS price ratio 0.5 (HIGH) |  | no FMP share-count row for this instrument within 5 days |
| UNIVASTU | 2025-10-13 | LEDGER_ONLY | SPLIT_OR_BONUS price ratio 0.333333 (HIGH) |  | no FMP share-count row for this instrument within 5 days |
| VIMTALABS | 2025-06-13 | LEDGER_ONLY | SPLIT_OR_BONUS price ratio 0.5 (HIGH) |  | no FMP share-count row for this instrument within 5 days |
| WEL | 2024-11-12 | LEDGER_ONLY | SPLIT_OR_BONUS price ratio 0.1 (HIGH) |  | no FMP share-count row for this instrument within 5 days |
| ZEEL | 2024-01-23 | LEDGER_ONLY | SPLIT_OR_BONUS price ratio 0.666667 (HIGH) |  | no FMP share-count row for this instrument within 5 days |
| 3IINFOLTD | 2021-08-30 | FMP_ONLY |  | CONSOLIDATION 1:10, factor 10 on 2021-08-30 | the detector could have seen this move; check the NSE closes on that date |
| AAATECH | 2022-09-13 | FMP_ONLY |  | SPLIT_OR_BONUS 3:2, factor 0.666667 on 2022-09-13 | the detector could have seen this move; check the NSE closes on that date |
| AAKASH | 2020-03-26 | FMP_ONLY |  | SPLIT_OR_BONUS 3:2, factor 0.666667 on 2020-03-26 | the detector could have seen this move; check the NSE closes on that date |
| AAKASH | 2022-02-03 | FMP_ONLY |  | SPLIT_OR_BONUS 10:1, factor 0.1 on 2022-02-03 | the detector could have seen this move; check the NSE closes on that date |
| AARON | 2019-08-29 | FMP_ONLY |  | SPLIT_OR_BONUS 11:10, factor 0.909091 on 2019-08-29 | factor 0.9091 is between 0.75 and 1.35: below the detector's threshold |
| AARON | 2020-09-03 | FMP_ONLY |  | SPLIT_OR_BONUS 21:11, factor 0.52381 on 2020-09-03 | factor 0.5238 is not one of the detector's clean ratios |
| AARON | 2025-08-25 | FMP_ONLY |  | SPLIT_OR_BONUS 2:1, factor 0.5 on 2025-08-25 | the detector could have seen this move; check the NSE closes on that date |
| AARTECH | 2024-08-09 | FMP_ONLY |  | SPLIT_OR_BONUS 3:2, factor 0.666667 on 2024-08-09 | the detector could have seen this move; check the NSE closes on that date |
| AARTIDRUGS | 2020-09-30 | FMP_ONLY |  | SPLIT_OR_BONUS 4:1, factor 0.25 on 2020-09-30 | the detector could have seen this move; check the NSE closes on that date |
| AARTIIND | 2019-09-27 | FMP_ONLY |  | SPLIT_OR_BONUS 2:1, factor 0.5 on 2019-09-27 | the detector could have seen this move; check the NSE closes on that date |
| AARTISURF | 2023-01-17 | FMP_ONLY |  | SPLIT_OR_BONUS 203:200, factor 0.985222 on 2023-01-17 | factor 0.9852 is between 0.75 and 1.35: below the detector's threshold |
| ABFRL | 2020-06-30 | FMP_ONLY |  | SPLIT_OR_BONUS 507:500, factor 0.986193 on 2020-06-30 | factor 0.9862 is between 0.75 and 1.35: below the detector's threshold |
| ABMINTLLTD | 2021-07-27 | FMP_ONLY |  | CONSOLIDATION 4:5, factor 1.25 on 2021-07-27 | factor 1.25 is between 0.75 and 1.35: below the detector's threshold |
| ACCURACY | 2023-02-15 | FMP_ONLY |  | SPLIT_OR_BONUS 10:1, factor 0.1 on 2023-02-15 | the detector could have seen this move; check the NSE closes on that date |
| ACEINTEG | 2021-10-07 | FMP_ONLY |  | SPLIT_OR_BONUS 3:2, factor 0.666667 on 2021-10-07 | the detector could have seen this move; check the NSE closes on that date |
| ACL | 2023-03-03 | FMP_ONLY |  | CONSOLIDATION 1:20, factor 20 on 2023-03-03 | the detector could have seen this move; check the NSE closes on that date |
| ACUTAAS | 2025-04-25 | FMP_ONLY |  | SPLIT_OR_BONUS 2:1, factor 0.5 on 2025-04-25 | the detector could have seen this move; check the NSE closes on that date |
| ADANIPOWER | 2025-09-22 | FMP_ONLY |  | SPLIT_OR_BONUS 5:1, factor 0.2 on 2025-09-22 | the detector could have seen this move; check the NSE closes on that date |
| ADFFOODS | 2023-09-11 | FMP_ONLY |  | SPLIT_OR_BONUS 5:1, factor 0.2 on 2023-09-11 | the detector could have seen this move; check the NSE closes on that date |
| ADROITINFO | 2024-01-19 | FMP_ONLY |  | SPLIT_OR_BONUS 359:250, factor 0.696379 on 2024-01-19 | factor 0.6964 is not one of the detector's clean ratios |
| ADVANIHOTR | 2024-03-20 | FMP_ONLY |  | SPLIT_OR_BONUS 2:1, factor 0.5 on 2024-03-20 | the detector could have seen this move; check the NSE closes on that date |
| AFFLE | 2021-10-07 | FMP_ONLY |  | SPLIT_OR_BONUS 5:1, factor 0.2 on 2021-10-07 | the detector could have seen this move; check the NSE closes on that date |
| AHLEAST | 2022-10-06 | FMP_ONLY |  | SPLIT_OR_BONUS 3:2, factor 0.666667 on 2022-10-06 | the detector could have seen this move; check the NSE closes on that date |
| AIIL | 2026-01-13 | FMP_ONLY |  | SPLIT_OR_BONUS 5:1, factor 0.2 on 2026-01-13 | the detector could have seen this move; check the NSE closes on that date |
| AJMERA | 2024-08-02 | FMP_ONLY |  | SPLIT_OR_BONUS 51:50, factor 0.980392 on 2024-08-02 | factor 0.9804 is between 0.75 and 1.35: below the detector's threshold |
| AJOONI | 2021-03-10 | FMP_ONLY |  | SPLIT_OR_BONUS 10:9, factor 0.9 on 2021-03-10 | factor 0.9 is between 0.75 and 1.35: below the detector's threshold |
| AJOONI | 2022-10-07 | FMP_ONLY |  | SPLIT_OR_BONUS 5:1, factor 0.2 on 2022-10-07 | the detector could have seen this move; check the NSE closes on that date |
| AJOONI | 2022-11-25 | FMP_ONLY |  | SPLIT_OR_BONUS 567:500, factor 0.881834 on 2022-11-25 | factor 0.8818 is between 0.75 and 1.35: below the detector's threshold |
| AKG | 2020-12-07 | FMP_ONLY |  | SPLIT_OR_BONUS 8:5, factor 0.625 on 2020-12-07 | factor 0.625 is not one of the detector's clean ratios |
| AKG | 2022-12-16 | FMP_ONLY |  | SPLIT_OR_BONUS 1129:500, factor 0.44287 on 2022-12-16 | factor 0.4429 is not one of the detector's clean ratios |

(586 in all, rarest kinds first; the source JSON has every one.)

## US daily prices: FMP eod_full vs Yahoo-sourced lake

From `docs/fmp/evidence/E10-S1-us-price-gate.json`, generated 2026-12-22T18:31:39+00:00. Gate verdict **FAIL** ({'G1_agreement': 'FAIL', 'G2_integrity': 'FAIL', 'G3_calendar': 'FAIL', 'G4_missing_sessions': 'FAIL', 'G5_delisted': 'FAIL'}). Symbols below the strict return rule: 11; below both rules: ['GLD', 'IWM'].

| Symbol | Common returns | Within 10 bps | Within 10 bps + rounding | Worst returns |
|---|---:|---:|---:|---|
| AVGO | 4255 | 0.874266 | 1.0 | 2009-10-27: fmp -0.01899 lake -0.02462; 2009-10-26: fmp -0.01863 lake -0.01308; 2009-10-12: fmp +0.00000 lake +0.00554 |
| AMZN | 5411 | 0.882462 | 1.0 | 2006-08-02: fmp -0.01515 lake -0.00874; 2006-08-01: fmp -0.01493 lake -0.02120; 2006-08-18: fmp +0.00690 lake +0.00103 |
| TSLA | 4030 | 0.886352 | 1.0 | 2011-02-04: fmp -0.01266 lake -0.00719; 2010-08-06: fmp -0.03676 lake -0.04205; 2011-01-03: fmp -0.00562 lake -0.00038 |
| AAPL | 5411 | 0.89891 | 0.99963 | 2005-07-07: fmp +0.00000 lake +0.00642; 2005-06-06: fmp -0.01460 lake -0.00837; 2005-07-15: fmp +0.01370 lake +0.01963 |
| NFLX | 5411 | 0.899464 | 0.999815 | 2012-05-11: fmp +0.07767 lake +0.06849; 2012-05-04: fmp -0.04587 lake -0.03725; 2011-10-26: fmp +0.01802 lake +0.02624 |
| BKNG | 5411 | 0.917206 | 1.0 | 2006-07-31: fmp +0.00000 lake -0.00812; 2006-07-28: fmp +0.01887 lake +0.02690; 2006-04-06: fmp +0.01000 lake +0.00199 |
| NVDA | 5411 | 0.934947 | 1.0 | 2016-06-10: fmp -0.01695 lake -0.02491; 2016-05-17: fmp +0.00952 lake +0.00213; 2016-05-18: fmp +0.01887 lake +0.02554 |
| TJX | 5411 | 0.973942 | 0.99963 | 2019-08-13: fmp +0.03160 lake +0.03519; 2019-08-12: fmp -0.02002 lake -0.02341; 2005-12-13: fmp +0.01573 lake +0.01397 |
| CRM | 5411 | 0.98041 | 1.0 | 2005-01-31: fmp +0.01484 lake +0.01783; 2005-01-28: fmp -0.00882 lake -0.01175; 2005-02-02: fmp -0.02632 lake -0.02920 |
| GLD | 5288 | 0.983737 | 0.984304 | 2006-01-19: fmp +0.01981 lake +0.02811; 2006-01-18: fmp -0.01357 lake -0.02153; 2008-08-13: fmp +0.00655 lake +0.01292 |
| IWM | 5411 | 0.986509 | 0.989281 | 2007-07-10: fmp -0.02951 lake -0.01641; 2007-07-09: fmp +0.01108 lake -0.00094; 2007-03-08: fmp +0.01351 lake +0.00754 |

