# E10-S1 — US price gate: FMP `eod_full` as `lake_v2/us-fmp-v1`

Generated 2026-12-22T18:31:39+00:00 by `scripts/backtest/fmp_price_gate.py` from `quarantine/fmp/dataset=eod_full/ingest_date=2026-12-22`. Raw numbers: `E10-S1-us-price-gate.json`.

**Verdict: FAIL** — G1 FAIL, G2 FAIL, G3 FAIL, G4 FAIL, G5 FAIL. A verdict is a recommendation; a person approves or rejects the dataset in the registry.

## Headline findings

Written after the run; rerunning `fmp_price_gate.py` regenerates everything else and keeps this section.

**Recommendation: do not approve this ingest for `lake_v2/us-fmp-v1`.** All five gates fail under the rule declared before the data landed, and the ingest's own validate report is FAIL (33 duplicate dates). The US programme keeps the Yahoo-sourced lake, as doc 14 §6 plans for this outcome. Nothing was promoted.

| Gate | Result | What drives it |
|---|---|---|
| G1 agreement (returns) | FAIL: 95 of 97 pass (86 strictly, 9 only on the rounding-aware rule) | The 9 are split-heavy names quoted to the cent at small adjusted prices (AAPL, AMZN, TSLA, NVDA, AVGO, NFLX, BKNG, …). **GLD and IWM fail both rules**: scattered closes differ by up to 0.5% (GLD, 81 returns in 2008) and 1.2% (IWM, 52 returns in 2007) on days whose volumes match (IWM) or nearly match (GLD). Which side is right needs a third source; we hold none (the LEAN data is exported from our own lake) |
| G2 integrity | FAIL: 55 rows on 22 duplicate (symbol, date) pairs, all inside single responses (FMP sends them; paging does not overlap) | Only 2 symbols: CLL (21 dates, 2025-01-02 … 2025-02-06, volume 0, some on weekends) and BNY (1974-03-05). 19 pairs conflict, 3 are identical; the full list is under G2. Curator version 3 leaves out every bar of a conflicting pair (neither is kept) and keeps an identical pair once, and counts both. CLL also has bars on NYSE holidays 1986–1990 and zero volume: it looks like more than one company under one ticker. 4 bars break low <= open, close <= high (COMS 2009-04-02 opens at 297,292.81) |
| G3 bars on closed days | FAIL: 3,966 rows (0.048%) against 0.01% | 3,650 are weekend rows, nearly all from I4 below; the rest are single bars on holidays |
| G4 missing sessions | FAIL: 0.84% against 0.5% | 51 symbols miss more than 5% of their sessions (BU 99%, MER 87%, RMG 75%, HCR 68%, …) and 65 have a run of 20 or more missing sessions: reused tickers and long suspensions folded into one series |
| G5 delisted names | FAIL: 76% end at their delisting date against 90% | 38 run past it, some by years (ACF delisted 2010 with bars to 2018: a reused ticker); some "delistings" are not (AVB, AvalonBay, listed as delisted 2026-08-17 and still trading). 12 end early, 8 of them by 11–13 days (just outside the 10-day window; merger completions, my inference) |

Also found:

- **I4, found after the rule was declared:** for about two-thirds of the symbols listed in 1974-01-06 … 1974-04-27 and 1975-02-23 … 1975-04-26, FMP dates every bar one day early (Sunday bars, no Friday bars). Those are the two emergency daylight-saving periods of the 1970s (the cause is my inference). The curator now leaves out such a symbol's bars in such a window (14,626 bars); it does not move them.
- **I3:** 462 of the 1,653 universe symbols returned no bars, and every one of them left the S&P 500 before 2020 (the brief expected about 521). This backfill therefore does not contain the pre-2020 leavers at all; a survivorship-free pre-2020 universe (E15-S3, E16-S3) cannot be built from it.
- **I1 total return:** 87 of 97 symbols agree with the Yahoo `adj_close` under one of the two rules; 10 do not (AAPL, AVGO, BKNG, IWM, NVDA, T, XLB, XLE, XLK, XLU).
- **I2 rounding:** 28.5% of all FMP bars are priced so low (split-adjusted) that two-decimal rounding alone can move a daily return by more than 10 bps; 77–90% of bars in the 1960s, 1970s and 1980s.
- **What the root would store.** `eod_full` is split-adjusted and not dividend-adjusted, to two decimals. The curator stores it unchanged as `close`, which is what `close` means in the Yahoo lake too, so `qe` computes the same split-correct price returns from either root; `adj_close` is null (total return needs FMP's `eod_dividend_adjusted` or a dividends table). Levels are adjusted for splits up to the ingest date, so a price-level rule on an old date sees a level the market did not show; each new ingest is a new build. Promote writes `lake_v2/us-fmp-v1/builds/build=<id>/ohlcv/market=US/…`; the build directory is the `lake_root` a `qe` config would name. Detail: `services/backtesting/providers/fmp/curators_prices.py`.
- **The curator and the layout work.** The preview build of the 97 overlap symbols (1,004,577 rows, 4,034 files, outside the lake) is read by `qe`'s own `OhlcvLake` and `load_panel` with no change to `qe`.
- **Promotion at full size needs a promote change** (memory, below). A tested patch is offered to the orchestrator.

Proposal to the orchestrator, not made here: validate's `duplicate_dates` check could downgrade a duplicate whose bars are byte-for-byte identical to a WARN (3 of the 22 pairs). Conflicting pairs should stay an ERROR; with the curator rule above they would be dropped, but the gate FAIL stays as evidence and nothing in the gate or the registry was changed.

What a second attempt would need, each a decision for the operator: a new ingest without the duplicate-date tickers, or a curator rule for them; a newly declared rule (this one is not relaxed after the fact) that judges symbols with ticker reuse through the instrument master's validity dates rather than by ticker; a third price source for GLD and IWM; the streaming promote.

## The rule (declared before the data landed)

Declared 2026-12-22T16:25:00Z, written into the script before any `eod_full` response existed. Gating: G1 agreement in returns space with the Yahoo lake on the overlap symbols (>= 99% of returns within 10 bps per symbol, or >= 99.9% within 10 bps plus the two-decimal rounding bound); G2 integrity; G3 bars on NYSE-closed days <= 0.01% of rows; G4 missing NYSE sessions <= 0.5% pooled; G5 >= 90% of delisted universe names end within 10 days before / 3 days after their delisting date. Informational: I1 total return, I2 rounding, I3 coverage. Full text in the script docstring.

## What was read

- FMP rows 8,346,318, symbols with bars 1,191, span 1962-01-02 … 2026-12-22.
- Ingest gate report (validate): {'verdict': 'FAIL', 'content_fingerprint': 'e8f2e2d4f553360e84a757a4482a7dc2e70d4068f138250195581273c3bd3aff', 'errors': 1, 'warnings': 2, 'rows': 8346318}.
- Dividend-adjusted ingest gate report: {'verdict': 'PASS', 'content_fingerprint': '85dae0dd4decae7f394d0a379b75b9e7baaa203303adedba143cc0e983e5bf27', 'errors': 0, 'warnings': 0, 'rows': 1005127}.

## G1 — agreement with the Yahoo lake, returns space

Symbols compared 97, judged 97: pass strictly 86, pass only on the rounding-aware rule 9, fail 2 ['GLD', 'IWM']. Not judged (< 250 common returns): [].
Pooled: 515,225 returns, 99.1687% within 10 bps; |difference| quantiles {"p50": 3.389002922737916e-08, "p90": 0.0001255538176582416, "p99": 0.0008520109983663841, "p999": 0.0035400599472149748, "max": 0.15003921031154477}.

| Symbol | Common returns | Within 10 bps | Within 10 bps + rounding | Levels within 0.1% | Worst returns |
|---|---:|---:|---:|---:|---|
| AVGO | 4255 | 87.4266% | 1 | 90.5075% | 2009-10-27: fmp -0.01899 lake -0.02462; 2009-10-26: fmp -0.01863 lake -0.01308; 2009-10-12: fmp +0.00000 lake +0.00554 |
| AMZN | 5411 | 88.2462% | 1 | 90.2624% | 2006-08-02: fmp -0.01515 lake -0.00874; 2006-08-01: fmp -0.01493 lake -0.02120; 2006-08-18: fmp +0.00690 lake +0.00103 |
| TSLA | 4030 | 88.6352% | 1 | 89.2334% | 2011-02-04: fmp -0.01266 lake -0.00719; 2010-08-06: fmp -0.03676 lake -0.04205; 2011-01-03: fmp -0.00562 lake -0.00038 |
| AAPL | 5411 | 89.8910% | 99.9630% | 92.8862% | 2005-07-07: fmp +0.00000 lake +0.00642; 2005-06-06: fmp -0.01460 lake -0.00837; 2005-07-15: fmp +0.01370 lake +0.01963 |
| NFLX | 5411 | 89.9464% | 99.9815% | 91.9254% | 2012-05-11: fmp +0.07767 lake +0.06849; 2012-05-04: fmp -0.04587 lake -0.03725; 2011-10-26: fmp +0.01802 lake +0.02624 |
| BKNG | 5411 | 91.7206% | 1 | 93.5144% | 2006-07-31: fmp +0.00000 lake -0.00812; 2006-07-28: fmp +0.01887 lake +0.02690; 2006-04-06: fmp +0.01000 lake +0.00199 |
| NVDA | 5411 | 93.4947% | 1 | 96.0089% | 2016-06-10: fmp -0.01695 lake -0.02491; 2016-05-17: fmp +0.00952 lake +0.00213; 2016-05-18: fmp +0.01887 lake +0.02554 |
| TJX | 5411 | 97.3942% | 99.9630% | 99.8891% | 2019-08-13: fmp +0.03160 lake +0.03519; 2019-08-12: fmp -0.02002 lake -0.02341; 2005-12-13: fmp +0.01573 lake +0.01397 |
| CRM | 5411 | 98.0410% | 1 | 99.2794% | 2005-01-31: fmp +0.01484 lake +0.01783; 2005-01-28: fmp -0.00882 lake -0.01175; 2005-02-02: fmp -0.02632 lake -0.02920 |
| GLD | 5288 | 98.3737% | 98.4304% | 98.9790% | 2006-01-19: fmp +0.01981 lake +0.02811; 2006-01-18: fmp -0.01357 lake -0.02153; 2008-08-13: fmp +0.00655 lake +0.01292 |
| IWM | 5411 | 98.6509% | 98.9281% | 99.2794% | 2007-07-10: fmp -0.02951 lake -0.01641; 2007-07-09: fmp +0.01108 lake -0.00094; 2007-03-08: fmp +0.01351 lake +0.00754 |
| GOOGL | 5411 | 99.1129% | 99.9446% | 99.9076% | 2005-09-14: fmp -0.03077 lake -0.02785; 2005-06-01: fmp +0.03602 lake +0.03870; 2005-09-15: fmp +0.00132 lake -0.00125 |

(The 12 symbols with the lowest strict agreement; all 97 are in the JSON.)

## G2 — integrity: FAIL

Rows 8,346,318; duplicate (symbol, date) 55; missing OHLC 0; non-positive 0 on 0 symbols; low/high breaks 4 (0.0000%); zero volume 75,377.

Duplicate dates: 22 (symbol, date) pairs on 2 symbols (BNY, CLL); 19 conflicting, 3 identical. The curator (version 3) leaves out every bar of a conflicting pair and keeps an identical pair once. All of them:

| Symbol | Date | Bars | Kind | Closes | Volumes |
|---|---|---:|---|---|---|
| BNY | 1974-03-05 | 2 | conflicting | [1.56, 1.57] | [0.0, 38471.0] |
| CLL | 2025-01-02 | 2 | conflicting | [1711.86, 1728.15] | [0.0] |
| CLL | 2025-01-06 | 2 | conflicting | [1721.29, 1736.07] | [0.0] |
| CLL | 2025-01-07 | 2 | conflicting | [1721.29, 1723.37] | [0.0] |
| CLL | 2025-01-12 | 2 | identical | [1704.01] | [0.0] |
| CLL | 2025-01-13 | 3 | conflicting | [1704.01, 1704.72] | [0.0] |
| CLL | 2025-01-14 | 3 | conflicting | [1704.72, 1728.56] | [0.0] |
| CLL | 2025-01-15 | 3 | conflicting | [1724.45, 1728.56] | [0.0] |
| CLL | 2025-01-16 | 3 | conflicting | [1724.45, 1739.82] | [0.0] |
| CLL | 2025-01-20 | 2 | identical | [1751.7] | [0.0] |
| CLL | 2025-01-21 | 3 | conflicting | [1751.7, 1761.91] | [0.0] |
| CLL | 2025-01-22 | 3 | conflicting | [1761.91, 1770.47] | [0.0] |
| CLL | 2025-01-23 | 3 | conflicting | [1765.93, 1770.47] | [0.0] |
| CLL | 2025-01-26 | 2 | identical | [1743.85] | [0.0] |
| CLL | 2025-01-27 | 3 | conflicting | [1743.85, 1757.25] | [0.0] |
| CLL | 2025-01-28 | 3 | conflicting | [1749.46, 1757.25] | [0.0] |
| CLL | 2025-01-29 | 3 | conflicting | [1749.46, 1757.33] | [0.0] |
| CLL | 2025-01-30 | 3 | conflicting | [1749.8, 1757.33] | [0.0] |
| CLL | 2025-02-03 | 2 | conflicting | [1738.58, 1748.54] | [0.0] |
| CLL | 2025-02-04 | 2 | conflicting | [1748.54, 1753.98] | [0.0] |
| CLL | 2025-02-05 | 2 | conflicting | [1753.98, 1759.78] | [0.0] |
| CLL | 2025-02-06 | 2 | conflicting | [1744.78, 1759.78] | [0.0] |

Low/high break examples: AMI 2000-02-22 O=1.0 H=5.1 L=4.0 C=4.1; COMS 2009-04-02 O=297292.81 H=230553.59 L=224486.41 C=224486.41; DIGI 2012-11-15 O=0.03 H=0.02 L=0.02 C=0.02; SFR 2023-11-07 O=0.03 H=0.02 L=0.02 C=0.02

## G3 — bars on days NYSE was closed: FAIL

3966 rows (0.0475%) on 197 dates; weekend rows 3650. The curator leaves all of them out.
Dates: 1974-01-06 (153), 1974-01-13 (152), 1974-01-20 (154), 1974-01-27 (152), 1974-02-03 (152), 1974-02-10 (151), 1974-02-18 (154), 1974-02-24 (153), 1974-03-03 (150), 1974-03-10 (150), 1974-03-17 (151), 1974-03-24 (151), 1974-03-31 (153), 1974-04-07 (148), 1974-04-14 (153), 1974-04-21 (148), 1975-02-23 (150), 1975-03-02 (151), 1975-03-09 (152), 1975-03-16 (153), 1975-03-23 (151), 1975-03-30 (153), 1975-04-06 (149), 1975-04-13 (153), 1975-04-20 (154), 1986-07-04 (1), 1986-11-27 (1), 1986-12-25 (1), 1987-01-01 (1), 1987-04-17 (1), 1987-07-03 (1), 1987-11-26 (1), 1987-12-25 (1), 1988-01-01 (1), 1988-04-01 (1), 1988-11-24 (1), 1989-03-24 (1), 1989-07-04 (1), 1989-11-23 (1), 1990-04-13 (1)

## G4 — missing NYSE sessions: FAIL

70,784 of 8,413,106 expected symbol-sessions (0.8414%). Symbols above 5%: 51 BU 2473/2497 (99.0%), MER 1511/1742 (86.7%), RMG 2437/3256 (74.8%), HCR 2878/4238 (67.9%), AXO 2777/4419 (62.8%), TSG 2602/4191 (62.1%), SPK 170/355 (47.9%), PSY 2130/4779 (44.6%), NES 820/1893 (43.3%), EP 3280/8231 (39.8%), GSX 1538/4132 (37.2%), SPLS 2146/5859 (36.6%), AT 2010/5859 (34.3%), ANV 995/3650 (27.3%), LNG 3208/11980 (26.8%), ESM 117/468 (25.0%), BUR 710/2950 (24.1%), UN 1404/5859 (24.0%), FERG 1406/5906 (23.8%), CTX 948/4188 (22.6%). Symbols with a run of 20+ missing sessions: 65 (AGN (62 sessions), AMCC (20 sessions), ANDV (30 sessions), ANSS (340 sessions), ANV (983 sessions), AT (1337 sessions), AVY (745 sessions), AXO (2744 sessions), BFI (82 sessions), BK (229 sessions), BNY (229 sessions), BRY (34 sessions), BU (2285 sessions), BUR (109 sessions), BVSN (675 sessions)).

**Derived calendar.** a date is an observed session when >= 50% of symbols listed then have a bar. From 1990-01-02: XNYS sessions not observed 0 (); observed sessions XNYS calls closed 0 ().

## G5 — delisted names: FAIL

Universe symbols in FMP's delisted list (US exchanges) 211; with bars 209; last bar within the window 159 (76.0800%); ending early 12; running past the delisting date 38; no bars 2.
Ending early: ABC last bar 2023-09-25, delisted 2025-03-15 (+537 d); ALXN last bar 2021-07-20, delisted 2021-07-31 (+11 d); BU last bar 2025-12-30, delisted 2026-06-08 (+160 d); CERN last bar 2022-06-07, delisted 2022-06-18 (+11 d); DEL last bar 2018-02-20, delisted 2018-03-05 (+13 d); ENDP last bar 2022-08-25, delisted 2022-09-14 (+20 d); IMS last bar 2016-09-30, delisted 2016-10-13 (+13 d); MJN last bar 2017-06-14, delisted 2017-06-26 (+12 d); MXIM last bar 2021-08-25, delisted 2021-09-05 (+11 d); PBCT last bar 2022-04-01, delisted 2022-04-14 (+13 d); RAI last bar 2017-07-24, delisted 2024-09-06 (+2601 d); XLNX last bar 2022-02-11, delisted 2022-02-24 (+13 d)
Running past: ACF last bar 2018-04-06, delisted 2010-10-01 (-2744 d), first bar 2003-09-10; AIC last bar 2024-01-30, delisted 2024-01-05 (-25 d), first bar 2015-03-20; ATVI last bar 2023-10-20, delisted 2023-10-12 (-8 d), first bar 1993-10-25; AVB last bar 2026-08-24, delisted 2026-08-17 (-7 d), first bar 1994-03-11; BFI last bar 2025-07-14, delisted 2025-01-16 (-179 d), first bar 2018-03-26; BRY last bar 2025-12-26, delisted 2025-12-18 (-8 d), first bar 2017-07-26; CA last bar 2026-05-26, delisted 2026-05-22 (-4 d), first bar 2023-12-15; CBH last bar 2024-08-30, delisted 2024-08-26 (-4 d), first bar 2017-06-28; CEM last bar 2024-09-10, delisted 2024-09-06 (-4 d), first bar 2010-06-25; CEN last bar 2023-10-19, delisted 2023-10-06 (-13 d), first bar 2013-09-26; CHK last bar 2024-10-29, delisted 2024-10-02 (-27 d), first bar 2021-02-10; CID last bar 2024-10-31, delisted 2024-10-23 (-8 d), first bar 2015-08-20; COX last bar 2017-03-20, delisted 2016-07-26 (-237 d), first bar 2011-01-13; CSC last bar 2021-09-10, delisted 2017-03-31 (-1624 d), first bar 2003-09-10; CTC last bar 2022-03-02, delisted 2015-01-08 (-2610 d), first bar 2007-12-31

## I1 — total return (dividend-adjusted), informational

Symbols judged 97: strict 76, rounding-aware only 11, below both 10 ['AAPL', 'AVGO', 'BKNG', 'IWM', 'NVDA', 'T', 'XLB', 'XLE', 'XLK', 'XLU']. Pooled within 10 bps 98.5383%; quantiles {"p50": 4.5860841368594585e-05, "p90": 0.0002864912128976993, "p99": 0.0012939205773893829, "p999": 0.004942770504886048, "max": 0.07101869418597428}.

## I2 — two-decimal rounding, informational

Closes with at most two decimals: 91.4019%. Bars by close level: {'below_1': 448403, '1_to_5': 1036158, '5_to_10': 894749, '10_and_above': 5963042}. Share of bars where rounding alone can move a daily return by more than 10 bps: 28.5209%; by decade {'1960': 0.8495, '1970': 0.9, '1980': 0.7706, '1990': 0.4473, '2000': 0.1824, '2010': 0.0893, '2020': 0.0813}. On the overlap symbols, 3.7886% of compared returns have a rounding bound above 10 bps.

## I3 — coverage, informational

Universe 1653; requested 1653; with bars 1191; no bars 462, of which 462 left the S&P 500 before 2020 per FMP's constituent history. Other no-bar symbols (0): .

## I4 — weeks FMP dates one day early (found after the rule was declared)

3,636 symbol-weeks on 156 symbols (17,597 rows) have a Sunday bar and no Friday bar: the whole week is dated one day early for that symbol. Weeks with 10 or more such symbols: 1974-01-06 … 1974-02-10; 1974-02-24 … 1974-04-21; 1975-02-23 … 1975-04-20 (week starting Sunday; symbols per week 148 to 154). Those are the two emergency daylight-saving periods of 1974 and 1975 (my inference about the cause); in them about two-thirds of the listed symbols are shifted and the rest are dated correctly. This accounts for nearly all of G3's weekend rows. The curator (version 2) leaves out 14,626 bars: a symbol's bars in a window where it has a Sunday bar. It does not move them.

## Promotion at this size

A build would hold 8,327,726 rows in 33,991 files for 1,191 symbols. One curated row dict measures 520 bytes; today's `promote` keeps the curator's rows and a checked copy of every file before it writes, about 8.7 GB. That is more than half of this machine's 16 GB, so promoting this dataset needs promote to check and write one file at a time. The curator already returns a lazy mapping built one file at a time; the promote change is in the shared module and is left to the orchestrator.

## Preview build (overlap symbols, outside the lake)

1,002,444 rows in 4034 files at `/private/tmp/claude-501/s/729070871092/scratchpad/agent-prices/preview-us-fmp`; curator version `3+instruments=b282c18839900634`. qe's `OhlcvLake` + `load_panel` read it back: {'symbols': ['AAPL', 'GLD', 'SPY', 'TLT'], 'dates': 252}.

