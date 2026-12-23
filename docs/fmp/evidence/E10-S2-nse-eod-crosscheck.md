# E10-S2 — FMP `eod-bulk` (.NS) against our NSE lake

Generated 2026-12-23T05:27:22+00:00 by `scripts/backtest/fmp_nse_crosscheck.py` from `quarantine/fmp/dataset=eod_bulk/ingest_date=2026-12-22`. Raw numbers and the full disagreement list: `E10-S2-nse-eod-crosscheck.json`.

**Verdict: DISAGREES** (rule declared 2026-12-22T16:40:00Z, before the bulk files landed: a date is CORROBORATED when >= 99% of matched symbol-dates agree within 0.1%; the cross-check is CORROBORATED when every NSE session date in the ingest is). FMP never changes the lake; this is a report.

Dates requested 20 (2026-06-15 … 2026-07-10); bulk rows 1,459,042, of which `.NS` 47,587 and `.BO` 74,750. Raw Bhavcopy files found for 20 dates.

## Headline findings

Written after the run; rerunning the script regenerates everything else and keeps this section.
Updated 2026-12-23: all 20 dates (2026-06-15 … 2026-07-10), fetched with the operator-approved pacing of one
bulk call per 5 minutes (no HTTP 429).

- **Verdict DISAGREES under the declared rule**: 37,349 matched symbol-dates, 97.9% within 0.1% (rule: 99% on
  every session date); no date reaches 99%. 770 disagreeing symbol-dates across 63 symbols.
- **Most of it is FMP re-adjusting history, not our closes**: 262 symbol-dates (16 symbols) are adjusted for
  splits FMP itself lists after the date; 291 (17 symbols) are whole simple factors with no FMP split record;
  19 are one constant factor (1 symbol). Together 572 of 770 (74%).
- **FMP serves other prices for some days**: 21 symbol-dates are NSE's last traded price instead of the close
  (14 symbols) and 9 are the previous close (8 symbols).
- **168 symbol-dates (29 symbols) are unexplained** (e.g. MWL, GANGAFORGE, GENESYS-type gaps, JUSTDIAL,
  GODREJIND); as on 2026-06-15, our close matches the raw Bhavcopy CLOSE_PRICE where checked.
- **Session dates**: FMP dates all 19 sessions correctly. On 2026-06-26, a CONFIRMED non-session in calendar v1,
  FMP still serves 31 `.NS` rows — FMP's date cannot be taken alone as proof of a session.
- **Use**: FMP `eod-bulk` is a useful *detector* of our own gaps and of corporate actions, never a source of NSE
  closes (NSE Bhavcopy stays primary, ADR-045). A daily standing cross-check must pull on the day, before later
  actions re-adjust it, at the paced rate.

## Session-date corroboration

| Date | Day | Calendar v1 | FMP .NS rows | Dated as asked | Same as previous date | Agreement |
|---|---|---|---:|---:|---:|---|
| 2026-06-15 | Mon | CONFIRMED session | 2513 | 2513 | None | agree |
| 2026-06-16 | Tue | CONFIRMED session | 2509 | 2509 | 0.0028 | agree |
| 2026-06-17 | Wed | CONFIRMED session | 2514 | 2514 | 0.0116 | agree |
| 2026-06-18 | Thu | CONFIRMED session | 2501 | 2501 | 0.0105 | agree |
| 2026-06-19 | Fri | CONFIRMED session | 2501 | 2501 | 0.0097 | agree |
| 2026-06-22 | Mon | CONFIRMED session | 2511 | 2511 | 0.002 | agree |
| 2026-06-23 | Tue | CONFIRMED session | 2496 | 2496 | 0.002 | agree |
| 2026-06-24 | Wed | CONFIRMED session | 2505 | 2505 | 0.0101 | agree |
| 2026-06-25 | Thu | CONFIRMED session | 2503 | 2503 | 0.0105 | agree |
| 2026-06-26 | Fri | CONFIRMED non-session | 31 | 31 | 0.0 | DISAGREE |
| 2026-06-29 | Mon | CONFIRMED session | 2507 | 2507 | 0.0 | agree |
| 2026-06-30 | Tue | CONFIRMED session | 2495 | 2495 | 0.004 | agree |
| 2026-07-01 | Wed | CONFIRMED session | 2509 | 2509 | 0.0109 | agree |
| 2026-07-02 | Thu | CONFIRMED session | 2505 | 2505 | 0.0093 | agree |
| 2026-07-03 | Fri | CONFIRMED session | 2512 | 2512 | 0.0096 | agree |
| 2026-07-06 | Mon | CONFIRMED session | 2504 | 2504 | 0.002 | agree |
| 2026-07-07 | Tue | CONFIRMED session | 2481 | 2481 | 0.0016 | agree |
| 2026-07-08 | Wed | CONFIRMED session | 2497 | 2497 | 0.0093 | agree |
| 2026-07-09 | Thu | CONFIRMED session | 2498 | 2498 | 0.0105 | agree |
| 2026-07-10 | Fri | CONFIRMED session | 2495 | 2495 | 0.0105 | agree |

## Symbol join

FMP `.NS` symbols 2551; lake symbols on these dates 2467; joined exactly 2010. FMP-only 541 (e.g. AAREYDRUGS, AATMAJ, ABAN, ABCIND, ABSMARINE, ACCENTMIC, AFFORDABLE, AFIL, AGARWALFT, AGASTYAEN, AGNI, AGRITECH, AGSTRA, AGUL, AHLWEST, AIMTRON, AISL, AKIKO, AKSHOPTFBR, ALKALI, ALPEXSOLAR, ALUWIND, AMEYA, ANIKINDS, ANKITMETAL); lake-only 457 (e.g. 3BBLACKBIO, ABGSEC, ABMKNO, ABSL10BANK, ABSLLIQUID, ABSLMSCIN, ABSLPSE, ACSTECH, ADVAIT, ADVANCE, ADVENTHTL, AEPL, AHCL, AKCAPIT, ALGOQUANT, ALPHA, ALPHAETF, ALPL30IETF, AMANTA, AMBALALSA, AMIRCHAND, AONEGOLD, AONELIQUID, AONENIFTY, AONESILVER).

## Closes — legacy root: DISAGREES

Matched symbol-dates 37,349; within 0.1%: 0.97933. Relative difference quantiles {"p50": 0.0, "p90": 0.0, "p99": 0.5, "p999": 9.0, "max": 9.0}; buckets {"<=0.01%": 36526, "0.01-0.1%": 51, "0.1-1%": 137, "1-5%": 39, ">5%": 596}. Disagreements 772 by kind {"fmp_adjusted_for_later_split": 263, "unexplained": 169, "simple_factor_no_fmp_split_record": 291, "constant_factor": 19, "fmp_is_last_price": 21, "fmp_is_prev_close": 9}. Leaving out the bars FMP re-adjusted for a split (named or a simple factor): 0.994075 within 0.1% of 36795.

| Date | Calendar v1 | FMP .NS | Lake | Matched | FMP only | Lake only | Within 0.1% | Corroborated |
|---|---|---:|---:|---:|---:|---:|---:|---|
| 2026-06-15 | CONFIRMED session NSE_FILE_SELF_DATED | 2513 | 2428 | 1989 | 524 | 439 | 0.980392 | False |
| 2026-06-16 | CONFIRMED session NSE_FILE_SELF_DATED | 2509 | 2431 | 1990 | 519 | 441 | 0.979899 | False |
| 2026-06-17 | CONFIRMED session NSE_FILE_SELF_DATED | 2514 | 2427 | 1988 | 526 | 439 | 0.974346 | False |
| 2026-06-18 | CONFIRMED session NSE_FILE_SELF_DATED | 2501 | 2420 | 1980 | 521 | 440 | 0.972727 | False |
| 2026-06-19 | CONFIRMED session NSE_FILE_SELF_DATED | 2501 | 2415 | 1976 | 525 | 439 | 0.973178 | False |
| 2026-06-22 | CONFIRMED session NSE_FILE_SELF_DATED | 2511 | 2419 | 1977 | 534 | 442 | 0.973698 | False |
| 2026-06-23 | CONFIRMED session NSE_FILE_SELF_DATED | 2496 | 2411 | 1974 | 522 | 437 | 0.972644 | False |
| 2026-06-24 | CONFIRMED session NSE_FILE_SELF_DATED | 2505 | 2408 | 1969 | 536 | 439 | 0.97613 | False |
| 2026-06-25 | CONFIRMED session NSE_FILE_SELF_DATED | 2503 | 2406 | 1968 | 535 | 438 | 0.973069 | False |
| 2026-06-26 | CONFIRMED non-session HOLIDAY_STALE_FILE_CONTINUITY | 31 | 2406 | 27 | 4 | 2379 | 0.925926 | False |
| 2026-06-29 | CONFIRMED session NSE_FILE_SELF_DATED | 2507 | 2404 | 1964 | 543 | 440 | 0.974542 | False |
| 2026-06-30 | CONFIRMED session NSE_FILE_SELF_DATED | 2495 | 2406 | 1966 | 529 | 440 | 0.983723 | False |
| 2026-07-01 | CONFIRMED session NSE_FILE_SELF_DATED | 2509 | 2407 | 1968 | 541 | 439 | 0.983232 | False |
| 2026-07-02 | CONFIRMED session NSE_FILE_SELF_DATED | 2505 | 2396 | 1957 | 548 | 439 | 0.983648 | False |
| 2026-07-03 | CONFIRMED session NSE_FILE_SELF_DATED | 2512 | 2384 | 1947 | 565 | 437 | 0.983564 | False |
| 2026-07-06 | CONFIRMED session NSE_FILE_SELF_DATED | 2504 | 2386 | 1948 | 556 | 438 | 0.9846 | False |
| 2026-07-07 | CONFIRMED session NSE_FILE_SELF_DATED | 2481 | 2382 | 1945 | 536 | 437 | 0.984576 | False |
| 2026-07-08 | CONFIRMED session NSE_FILE_SELF_DATED | 2497 | 2378 | 1942 | 555 | 436 | 0.984552 | False |
| 2026-07-09 | CONFIRMED session NSE_FILE_SELF_DATED | 2498 | 2374 | 1938 | 560 | 436 | 0.98452 | False |
| 2026-07-10 | CONFIRMED session NSE_FILE_SELF_DATED | 2495 | 2370 | 1936 | 559 | 434 | 0.985537 | False |

## Closes — corrected root: DISAGREES

Matched symbol-dates 37,322; within 0.1%: 0.979369. Relative difference quantiles {"p50": 0.0, "p90": 0.0, "p99": 0.5, "p999": 6.402822, "max": 9.0}; buckets {"<=0.01%": 36501, "0.01-0.1%": 51, "0.1-1%": 137, "1-5%": 39, ">5%": 594}. Disagreements 770 by kind {"fmp_adjusted_for_later_split": 262, "unexplained": 168, "simple_factor_no_fmp_split_record": 291, "constant_factor": 19, "fmp_is_last_price": 21, "fmp_is_prev_close": 9}. Leaving out the bars FMP re-adjusted for a split (named or a simple factor): 0.994098 within 0.1% of 36769.

| Date | Calendar v1 | FMP .NS | Lake | Matched | FMP only | Lake only | Within 0.1% | Corroborated |
|---|---|---:|---:|---:|---:|---:|---:|---|
| 2026-06-15 | CONFIRMED session NSE_FILE_SELF_DATED | 2513 | 2428 | 1989 | 524 | 439 | 0.980392 | False |
| 2026-06-16 | CONFIRMED session NSE_FILE_SELF_DATED | 2509 | 2431 | 1990 | 519 | 441 | 0.979899 | False |
| 2026-06-17 | CONFIRMED session NSE_FILE_SELF_DATED | 2514 | 2427 | 1988 | 526 | 439 | 0.974346 | False |
| 2026-06-18 | CONFIRMED session NSE_FILE_SELF_DATED | 2501 | 2420 | 1980 | 521 | 440 | 0.972727 | False |
| 2026-06-19 | CONFIRMED session NSE_FILE_SELF_DATED | 2501 | 2415 | 1976 | 525 | 439 | 0.973178 | False |
| 2026-06-22 | CONFIRMED session NSE_FILE_SELF_DATED | 2511 | 2419 | 1977 | 534 | 442 | 0.973698 | False |
| 2026-06-23 | CONFIRMED session NSE_FILE_SELF_DATED | 2496 | 2411 | 1974 | 522 | 437 | 0.972644 | False |
| 2026-06-24 | CONFIRMED session NSE_FILE_SELF_DATED | 2505 | 2408 | 1969 | 536 | 439 | 0.97613 | False |
| 2026-06-25 | CONFIRMED session NSE_FILE_SELF_DATED | 2503 | 2406 | 1968 | 535 | 438 | 0.973069 | False |
| 2026-06-26 | CONFIRMED non-session HOLIDAY_STALE_FILE_CONTINUITY | 31 | 0 | 0 | 31 | 0 | None | False |
| 2026-06-29 | CONFIRMED session NSE_FILE_SELF_DATED | 2507 | 2404 | 1964 | 543 | 440 | 0.974542 | False |
| 2026-06-30 | CONFIRMED session NSE_FILE_SELF_DATED | 2495 | 2406 | 1966 | 529 | 440 | 0.983723 | False |
| 2026-07-01 | CONFIRMED session NSE_FILE_SELF_DATED | 2509 | 2407 | 1968 | 541 | 439 | 0.983232 | False |
| 2026-07-02 | CONFIRMED session NSE_FILE_SELF_DATED | 2505 | 2396 | 1957 | 548 | 439 | 0.983648 | False |
| 2026-07-03 | CONFIRMED session NSE_FILE_SELF_DATED | 2512 | 2384 | 1947 | 565 | 437 | 0.983564 | False |
| 2026-07-06 | CONFIRMED session NSE_FILE_SELF_DATED | 2504 | 2386 | 1948 | 556 | 438 | 0.9846 | False |
| 2026-07-07 | CONFIRMED session NSE_FILE_SELF_DATED | 2481 | 2382 | 1945 | 536 | 437 | 0.984576 | False |
| 2026-07-08 | CONFIRMED session NSE_FILE_SELF_DATED | 2497 | 2378 | 1942 | 555 | 436 | 0.984552 | False |
| 2026-07-09 | CONFIRMED session NSE_FILE_SELF_DATED | 2498 | 2374 | 1938 | 560 | 436 | 0.98452 | False |
| 2026-07-10 | CONFIRMED session NSE_FILE_SELF_DATED | 2495 | 2370 | 1936 | 559 | 434 | 0.985537 | False |

## Largest disagreements (corrected root)

| Symbol | Date | FMP close | Lake close | Diff | Lake prev close | Raw LAST_PRICE | Kind |
|---|---|---:|---:|---:|---:|---:|---|
| CCAVENUE | 2026-06-15 | 137.9 | 13.79 | +900.0000% | 13.5 | 13.88 | fmp_adjusted_for_later_split |
| MITTAL | 2026-06-15 | 10.4 | 1.04 | +900.0000% | 1.01 | 1.05 | fmp_adjusted_for_later_split |
| CCAVENUE | 2026-06-16 | 143.1 | 14.31 | +900.0000% | 13.79 | 14.36 | fmp_adjusted_for_later_split |
| MITTAL | 2026-06-16 | 10.3 | 1.03 | +900.0000% | 1.04 | 1.04 | fmp_adjusted_for_later_split |
| CCAVENUE | 2026-06-17 | 142.8 | 14.28 | +900.0000% | 14.31 | 14.33 | fmp_adjusted_for_later_split |
| MITTAL | 2026-06-17 | 10.2 | 1.02 | +900.0000% | 1.03 | 1.03 | fmp_adjusted_for_later_split |
| CCAVENUE | 2026-06-18 | 150.1 | 15.01 | +900.0000% | 14.28 | 15.03 | fmp_adjusted_for_later_split |
| MITTAL | 2026-06-18 | 10.0 | 1.0 | +900.0000% | 1.02 | 1.01 | fmp_adjusted_for_later_split |
| CCAVENUE | 2026-06-19 | 150.7 | 15.07 | +900.0000% | 15.01 | 15.1 | fmp_adjusted_for_later_split |
| MITTAL | 2026-06-19 | 10.0 | 1.0 | +900.0000% | 1.0 | 0.98 | fmp_adjusted_for_later_split |
| CCAVENUE | 2026-06-22 | 150.0 | 15.0 | +900.0000% | 15.07 | 15.01 | fmp_adjusted_for_later_split |
| MITTAL | 2026-06-22 | 9.8 | 0.98 | +900.0000% | 1.0 | 1.0 | fmp_adjusted_for_later_split |
| CCAVENUE | 2026-06-23 | 150.4 | 15.04 | +900.0000% | 15.0 | 15.04 | fmp_adjusted_for_later_split |
| MITTAL | 2026-06-23 | 10.0 | 1.0 | +900.0000% | 0.98 | 1.0 | fmp_adjusted_for_later_split |
| MITTAL | 2026-06-24 | 9.8 | 0.98 | +900.0000% | 1.0 | 0.99 | fmp_adjusted_for_later_split |
| CCAVENUE | 2026-06-24 | 156.3 | 15.63 | +900.0000% | 15.04 | 15.6 | fmp_adjusted_for_later_split |
| CCAVENUE | 2026-06-25 | 160.7 | 16.07 | +900.0000% | 15.63 | 16.05 | fmp_adjusted_for_later_split |
| MITTAL | 2026-06-25 | 9.8 | 0.98 | +900.0000% | 0.98 | 0.99 | fmp_adjusted_for_later_split |
| MITTAL | 2026-06-29 | 9.4 | 0.94 | +900.0000% | 0.98 | 0.97 | fmp_adjusted_for_later_split |
| CCAVENUE | 2026-06-29 | 167.9 | 16.79 | +900.0000% | 16.07 | 16.82 | fmp_adjusted_for_later_split |
| CCAVENUE | 2026-06-30 | 164.9 | 16.49 | +900.0000% | 16.79 | 16.46 | fmp_adjusted_for_later_split |
| MITTAL | 2026-06-30 | 9.8 | 0.98 | +900.0000% | 0.94 | 0.99 | fmp_adjusted_for_later_split |
| CCAVENUE | 2026-07-01 | 173.1 | 17.31 | +900.0000% | 16.49 | 17.45 | fmp_adjusted_for_later_split |
| MITTAL | 2026-07-01 | 9.7 | 0.97 | +900.0000% | 0.98 | 0.97 | fmp_adjusted_for_later_split |
| CCAVENUE | 2026-07-02 | 173.7 | 17.37 | +900.0000% | 17.31 | 17.42 | fmp_adjusted_for_later_split |
| MITTAL | 2026-07-02 | 9.7 | 0.97 | +900.0000% | 0.97 | 0.98 | fmp_adjusted_for_later_split |
| CCAVENUE | 2026-07-03 | 170.8 | 17.08 | +900.0000% | 17.37 | 17.14 | fmp_adjusted_for_later_split |
| MITTAL | 2026-07-03 | 9.6 | 0.96 | +900.0000% | 0.97 | 0.97 | fmp_adjusted_for_later_split |
| CCAVENUE | 2026-07-06 | 169.3 | 16.93 | +900.0000% | 17.08 | 16.94 | fmp_adjusted_for_later_split |
| MITTAL | 2026-07-06 | 9.5 | 0.95 | +900.0000% | 0.96 | 0.96 | fmp_adjusted_for_later_split |
| MITTAL | 2026-07-07 | 9.4 | 0.94 | +900.0000% | 0.95 | 0.94 | fmp_adjusted_for_later_split |
| CCAVENUE | 2026-07-07 | 168.4 | 16.84 | +900.0000% | 16.93 | 16.77 | fmp_adjusted_for_later_split |
| CCAVENUE | 2026-07-08 | 162.3 | 16.23 | +900.0000% | 16.84 | 16.27 | fmp_adjusted_for_later_split |
| MITTAL | 2026-07-08 | 9.4 | 0.94 | +900.0000% | 0.94 | 0.94 | fmp_adjusted_for_later_split |
| CCAVENUE | 2026-07-09 | 171.2 | 17.12 | +900.0000% | 16.23 | 17.22 | fmp_adjusted_for_later_split |
| MITTAL | 2026-07-09 | 9.4 | 0.94 | +900.0000% | 0.94 | 0.94 | fmp_adjusted_for_later_split |
| CCAVENUE | 2026-07-10 | 181.0 | 18.1 | +900.0000% | 17.12 | 18.08 | fmp_adjusted_for_later_split |
| MITTAL | 2026-07-10 | 9.1 | 0.91 | +900.0000% | 0.94 | 0.91 | fmp_adjusted_for_later_split |
| KOTYARK | 2026-06-15 | 37.15 | 408.7 | -90.9102% | 409.6 | 409.0 | fmp_adjusted_for_later_split |
| KOTYARK | 2026-06-19 | 35.75 | 393.3 | -90.9102% | 400.0 | 388.0 | fmp_adjusted_for_later_split |
| KOTYARK | 2026-06-23 | 41.25 | 453.8 | -90.9101% | 441.3 | 455.0 | fmp_adjusted_for_later_split |
| KOTYARK | 2026-06-18 | 36.36 | 400.0 | -90.9100% | 399.25 | 397.3 | fmp_adjusted_for_later_split |
| KOTYARK | 2026-06-16 | 36.75 | 404.25 | -90.9091% | 408.7 | 405.0 | fmp_adjusted_for_later_split |
| KOTYARK | 2026-06-22 | 40.12 | 441.3 | -90.9087% | 393.3 | 445.5 | fmp_adjusted_for_later_split |
| KOTYARK | 2026-06-17 | 36.3 | 399.25 | -90.9080% | 404.25 | 399.05 | fmp_adjusted_for_later_split |
| MWL | 2026-06-16 | 37.16 | 375.25 | -90.0973% | 377.0 | 372.3 | unexplained |
| MWL | 2026-06-18 | 37.19 | 373.95 | -90.0548% | 371.7 | 374.0 | unexplained |
| MWL | 2026-06-23 | 37.07 | 372.7 | -90.0537% | 376.25 | 371.0 | unexplained |
| MWL | 2026-06-19 | 37.44 | 375.85 | -90.0386% | 373.95 | 377.0 | unexplained |
| MWL | 2026-06-17 | 37.1 | 371.7 | -90.0188% | 375.25 | 372.9 | unexplained |
| MWL | 2026-06-24 | 36.73 | 367.75 | -90.0122% | 372.7 | 367.05 | unexplained |
| TEMBO | 2026-06-24 | 54.4 | 544.45 | -90.0083% | 548.7 | 549.95 | unexplained |
| TEMBO | 2026-06-25 | 55.4 | 554.35 | -90.0063% | 544.45 | 550.05 | unexplained |
| TEMBO | 2026-07-10 | 55.7 | 557.35 | -90.0063% | 565.05 | 559.85 | unexplained |
| TEMBO | 2026-07-08 | 56.6 | 566.35 | -90.0062% | 576.5 | 567.3 | unexplained |
| TEMBO | 2026-06-18 | 57.0 | 570.35 | -90.0061% | 569.8 | 573.45 | unexplained |
| TEMBO | 2026-07-06 | 56.7 | 567.25 | -90.0044% | 577.05 | 569.8 | simple_factor_no_fmp_split_record |
| TEMBO | 2026-06-29 | 55.2 | 552.2 | -90.0036% | 554.35 | 554.45 | simple_factor_no_fmp_split_record |
| TEMBO | 2026-07-01 | 58.8 | 588.15 | -90.0026% | 570.85 | 587.3 | simple_factor_no_fmp_split_record |
| MWL | 2026-07-01 | 37.78 | 377.85 | -90.0013% | 375.75 | 378.25 | simple_factor_no_fmp_split_record |

(770 in all; the JSON has every one.)

