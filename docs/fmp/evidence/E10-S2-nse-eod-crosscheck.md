# E10-S2 — FMP `eod-bulk` (.NS) against our NSE lake

Generated 2026-12-22T20:01:14+00:00 by `scripts/backtest/fmp_nse_crosscheck.py` from `quarantine/fmp/dataset=eod_bulk/ingest_date=2026-12-22`. Raw numbers and the full disagreement list: `E10-S2-nse-eod-crosscheck.json`.

**Verdict: DISAGREES** (rule declared 2026-12-22T16:40:00Z, before the bulk files landed: a date is CORROBORATED when >= 99% of matched symbol-dates agree within 0.1%; the cross-check is CORROBORATED when every NSE session date in the ingest is). FMP never changes the lake; this is a report.

Dates requested 1 (2026-06-15 … 2026-06-15); bulk rows 77,256, of which `.NS` 2,513 and `.BO` 3,944. Raw Bhavcopy files found for 1 dates.

## Headline findings

Written after the run; rerunning the script regenerates everything else and keeps this section.

**The evidence is one date only (2026-06-15).** 20 dates were planned (2026-06-15 … 2026-07-10). FMP answered the second `eod-bulk` call with HTTP 429 ("Limit Reach … bulk endpoint"), the runner stopped, and nothing is re-fetched until the operator decides on pacing. Every number below is for that one session.

- **Verdict DISAGREES under the declared rule** (98.04% of 1,989 matched symbols within 0.1%, against 99%). Both NSE roots give identical results for this date.
- **The disagreement is FMP re-adjusting history, not our closes.** 32 of the 39 disagreements are whole split or bonus factors: 16 match FMP's own `splits_in` events dated after 2026-06-15 (TECHM 2:1 bonus on 2026-11-30, CCAVENUE 1:10 consolidation on 2026-10-13, …), and 16 more are simple factors (0.5, 0.2, 0.1, 0.4, …) with no event in FMP's split list. A bulk file requested in December for a June date comes back adjusted for later splits, so it cannot be compared with Bhavcopy's as-traded closes without FMP's split list. Leaving those 32 out, 99.64% of 1,957 agree within 0.1%.
- **7 are unexplained**: MWL (-89.9%, near but not exactly a factor of 10), GENESYS (-31.7%), GANGAFORGE (-20.6%), and four within 0.12–0.38% (BFUTILITIE, BAJEL, BLAL, GRAUWEIL). In every case our close equals the raw Bhavcopy CLOSE_PRICE.
- **Session date corroborated**: FMP has 2,513 `.NS` rows dated 2026-06-15, a CONFIRMED session in calendar v1.
- **Symbol join**: 1,989 joined exactly; 524 FMP-only `.NS` symbols and 439 lake-only. Of the 200 FMP-only symbols listed in the JSON, 182 traded that day in a series the lake does not keep (BE 78, SME boards SM/ST 81, BZ 21, RR 2, per the raw Bhavcopy) and 18 are not in the file. The lake-only list includes many ETFs (ABSL10BANK, AONENIFTY, AUTOBEES, …); it was not analysed further.
- For a daily standing cross-check, `eod-bulk` must be pulled on the day (before later corporate actions re-adjust it) and paced below FMP's bulk limit. Both are operator decisions.

## Session-date corroboration

| Date | Day | Calendar v1 | FMP .NS rows | Dated as asked | Same as previous date | Agreement |
|---|---|---|---:|---:|---:|---|
| 2026-06-15 | Mon | CONFIRMED session | 2513 | 2513 | None | agree |

## Symbol join

FMP `.NS` symbols 2513; lake symbols on these dates 2428; joined exactly 1989. FMP-only 524 (e.g. AAREYDRUGS, AATMAJ, ABAN, ABCIND, ABMINTLLTD, ABSMARINE, ACCENTMIC, AFFORDABLE, AFIL, AGARWALFT, AGASTYAEN, AGNI, AGRITECH, AGSTRA, AHLWEST, AIMTRON, AKIKO, AKSHOPTFBR, ALKALI, ALPEXSOLAR, ALUWIND, AMEYA, ANIKINDS, ANKITMETAL, ANLON); lake-only 439 (e.g. 3BBLACKBIO, ABGSEC, ABMKNO, ABSL10BANK, ABSLLIQUID, ABSLPSE, ACSTECH, ADVAIT, ADVANCE, ADVENTHTL, AEPL, AHCL, AKCAPIT, ALGOQUANT, ALPHA, ALPHAETF, ALPL30IETF, AMANTA, AMBALALSA, AMIRCHAND, AONEGOLD, AONELIQUID, AONENIFTY, AONESILVER, AONETMMQ50).

## Closes — legacy root: DISAGREES

Matched symbol-dates 1,989; within 0.1%: 0.980392. Relative difference quantiles {"p50": 0.0, "p90": 0.0, "p99": 0.5, "p999": 1.006193, "max": 9.0}; buckets {"<=0.01%": 1950, "0.01-0.1%": 0, "0.1-1%": 4, "1-5%": 1, ">5%": 34}. Disagreements 39 by kind {"fmp_adjusted_for_later_split": 16, "unexplained": 7, "simple_factor_no_fmp_split_record": 16}. Leaving out the bars FMP re-adjusted for a split (named or a simple factor): 0.996423 within 0.1% of 1957.

| Date | Calendar v1 | FMP .NS | Lake | Matched | FMP only | Lake only | Within 0.1% | Corroborated |
|---|---|---:|---:|---:|---:|---:|---:|---|
| 2026-06-15 | CONFIRMED session NSE_FILE_SELF_DATED | 2513 | 2428 | 1989 | 524 | 439 | 0.980392 | False |

## Closes — corrected root: DISAGREES

Matched symbol-dates 1,989; within 0.1%: 0.980392. Relative difference quantiles {"p50": 0.0, "p90": 0.0, "p99": 0.5, "p999": 1.006193, "max": 9.0}; buckets {"<=0.01%": 1950, "0.01-0.1%": 0, "0.1-1%": 4, "1-5%": 1, ">5%": 34}. Disagreements 39 by kind {"fmp_adjusted_for_later_split": 16, "unexplained": 7, "simple_factor_no_fmp_split_record": 16}. Leaving out the bars FMP re-adjusted for a split (named or a simple factor): 0.996423 within 0.1% of 1957.

| Date | Calendar v1 | FMP .NS | Lake | Matched | FMP only | Lake only | Within 0.1% | Corroborated |
|---|---|---:|---:|---:|---:|---:|---:|---|
| 2026-06-15 | CONFIRMED session NSE_FILE_SELF_DATED | 2513 | 2428 | 1989 | 524 | 439 | 0.980392 | False |

## Largest disagreements (corrected root)

| Symbol | Date | FMP close | Lake close | Diff | Lake prev close | Raw LAST_PRICE | Kind |
|---|---|---:|---:|---:|---:|---:|---|
| CCAVENUE | 2026-06-15 | 137.9 | 13.79 | +900.0000% | 13.5 | 13.88 | fmp_adjusted_for_later_split |
| MITTAL | 2026-06-15 | 10.4 | 1.04 | +900.0000% | 1.01 | 1.05 | fmp_adjusted_for_later_split |
| KOTYARK | 2026-06-15 | 37.15 | 408.7 | -90.9102% | 409.6 | 409.0 | fmp_adjusted_for_later_split |
| JSWDULUX | 2026-06-15 | 324.26 | 3242.6 | -90.0000% | 3168.4 | 3235.0 | simple_factor_no_fmp_split_record |
| TEMBO | 2026-06-15 | 56.8 | 567.8 | -89.9965% | 548.1 | 569.0 | simple_factor_no_fmp_split_record |
| MWL | 2026-06-15 | 37.94 | 377.0 | -89.9363% | 379.55 | 378.9 | unexplained |
| ZFCVINDIA | 2026-06-15 | 2515.33 | 15092.0 | -83.3334% | 14714.0 | 15090.0 | fmp_adjusted_for_later_split |
| KRISHANA | 2026-06-15 | 135.31 | 676.55 | -80.0000% | 673.6 | 673.55 | simple_factor_no_fmp_split_record |
| INTERARCH | 2026-06-15 | 366.74 | 1833.7 | -80.0000% | 1792.6 | 1837.0 | simple_factor_no_fmp_split_record |
| SPAL | 2026-06-15 | 173.57 | 867.85 | -80.0000% | 796.05 | 854.7 | simple_factor_no_fmp_split_record |
| JLHL | 2026-06-15 | 265.2 | 1326.0 | -80.0000% | 1315.7 | 1325.0 | simple_factor_no_fmp_split_record |
| KAPSTON | 2026-06-15 | 68.9 | 344.5 | -80.0000% | 339.2 | 344.1 | simple_factor_no_fmp_split_record |
| KMEW | 2026-06-15 | 394.56 | 1972.8 | -80.0000% | 1922.6 | 1961.5 | simple_factor_no_fmp_split_record |
| MBAPL | 2026-06-15 | 113.33 | 566.65 | -80.0000% | 563.3 | 569.5 | simple_factor_no_fmp_split_record |
| BANSALWIRE | 2026-06-15 | 62.69 | 313.45 | -80.0000% | 303.85 | 313.5 | simple_factor_no_fmp_split_record |
| GOODLUCK | 2026-06-15 | 441.4 | 1324.2 | -66.6667% | 1313.2 | 1326.0 | fmp_adjusted_for_later_split |
| PASHUPATI | 2026-06-15 | 34.94 | 87.36 | -60.0046% | 88.37 | 87.3 | fmp_adjusted_for_later_split |
| VGL | 2026-06-15 | 30.01 | 75.03 | -60.0027% | 69.83 | 75.54 | simple_factor_no_fmp_split_record |
| POCL | 2026-06-15 | 514.24 | 1285.6 | -60.0000% | 1263.6 | 1283.0 | simple_factor_no_fmp_split_record |
| KIRLPNU | 2026-06-15 | 814.6 | 1629.2 | -50.0000% | 1606.0 | 1625.1 | simple_factor_no_fmp_split_record |
| MOLDTECH | 2026-06-15 | 63.12 | 126.24 | -50.0000% | 126.76 | 125.1 | fmp_adjusted_for_later_split |
| TECHM | 2026-06-15 | 712.8 | 1425.6 | -50.0000% | 1429.2 | 1426.9 | fmp_adjusted_for_later_split |
| MOLDTKPAC | 2026-06-15 | 347.9 | 695.8 | -50.0000% | 676.1 | 700.0 | fmp_adjusted_for_later_split |
| CONCORDBIO | 2026-06-15 | 690.1 | 1380.2 | -50.0000% | 1353.8 | 1376.3 | fmp_adjusted_for_later_split |
| NARMADA | 2026-06-15 | 18.55 | 37.1 | -50.0000% | 37.05 | 37.6 | simple_factor_no_fmp_split_record |
| TDPOWERSYS | 2026-06-15 | 598.3 | 1196.6 | -50.0000% | 1192.8 | 1196.7 | simple_factor_no_fmp_split_record |
| PGIL | 2026-06-15 | 847.45 | 1694.9 | -50.0000% | 1630.9 | 1692.4 | fmp_adjusted_for_later_split |
| CHOICEIN | 2026-06-15 | 351.13 | 702.25 | -49.9993% | 673.5 | 704.0 | fmp_adjusted_for_later_split |
| BLSE | 2026-06-15 | 117.13 | 234.25 | -49.9979% | 228.4 | 235.0 | simple_factor_no_fmp_split_record |
| GENESYS | 2026-06-15 | 215.22 | 315.3 | -31.7412% | 317.7 | 317.9 | unexplained |
| HARDWYN | 2026-06-15 | 17.12 | 23.97 | -28.5774% | 23.83 | 23.96 | fmp_adjusted_for_later_split |
| GOLDIAM | 2026-06-15 | 351.75 | 469.0 | -25.0000% | 478.8 | 465.2 | fmp_adjusted_for_later_split |
| BRIGADE | 2026-06-15 | 513.08 | 684.1 | -24.9993% | 678.6 | 687.95 | fmp_adjusted_for_later_split |
| GANGAFORGE | 2026-06-15 | 2.04 | 2.57 | -20.6226% | 2.53 | 2.52 | unexplained |
| OLAELEC | 2026-06-15 | 43.34 | 44.12 | -1.7679% | 45.74 | 44.23 | fmp_adjusted_for_later_split |
| BFUTILITIE | 2026-06-15 | 611.4 | 613.75 | -0.3829% | 621.85 | 612.9 | unexplained |
| BAJEL | 2026-06-15 | 199.1 | 199.49 | -0.1955% | 198.49 | 199.0 | unexplained |
| BLAL | 2026-06-15 | 184.55 | 184.19 | +0.1955% | 182.8 | 184.0 | unexplained |
| GRAUWEIL | 2026-06-15 | 77.0 | 77.09 | -0.1167% | 72.61 | 76.9 | unexplained |

(39 in all; the JSON has every one.)

