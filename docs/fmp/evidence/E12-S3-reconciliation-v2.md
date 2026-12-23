# E12-S3 — FMP Indian splits against the detector ledger `nse-ca-v1`

Generated 2026-12-22T22:36:48Z by `scripts/backtest/reconcile_corporate_actions.py` (no network).

**Verdict: PASS** — HIGH-confidence match rate 92.7% (290 of 313), threshold 90%.

This is a report. It changes neither the ledger nor the FMP rows and approves nothing.

## Inputs

- Ledger: `governance/corporate_actions/nse-ca-v2.json` version `v2`, digest `8c67873fd6165d141b14f68684e92a98b9f4696f9afa35b894176490d6d813d9`, 488 events.
- FMP: `backtest-data/lake/reference/corporate_actions/dataset=splits_in/build=f78a0d15bb6d2eae` (market=NSE/part-0.parquet); ingest `quarantine/fmp/dataset=splits_in/ingest_date=2026-12-22`; curator version `1+resolver=2+instruments=eb4f63ce5c8022df`.
- Instrument master build `eb4f63ce5c8022df`.
- Request list: `docs/fmp/evidence/universes/in_universe.txt` (2275 symbols; 2275 map to instruments).

## Pre-declared gate

Declared at 2026-12-22T16:20:00Z, before any `splits_in` data existed on disk and before any
comparison was run. Unchanged since.

**Scope.** Ledger `governance/corporate_actions/nse-ca-v1.json` (detector `ca_detect/1`, read-only).
Overlap window 2019-08-26 to 2026-09-30: the ledger's panel is `nse-cal-v1`, 2019-08-23 to
2026-09-30 (docs/fmp/02), and the first date a one-day ratio can be measured is the second session.
A ledger event is **compared** when its NSE symbol maps to an instrument in the instrument master
(`nse` key, as of the ex-date) and that instrument's FMP symbol was in the `splits_in` request list
(`docs/fmp/evidence/universes/in_universe.txt`). Other ledger events are counted as not compared,
with the reason.

**Match.** A compared ledger event is matched when FMP has, for the same instrument and the same
ex-date, a share-count row (SPLIT_OR_BONUS or CONSOLIDATION) whose `price_factor` is within 2.5%
of the ledger's `snapped_ratio` (2.5% is the detector's own snap tolerance). Two or more FMP rows on
that date whose factors multiply to within 2.5% of the ledger ratio also match (a split and a bonus
on one day show as one price move).

**Rule.** Of the compared ledger events with confidence HIGH, at least **90%** are matched.
Verdict PASS or FAIL; NO_DATA when nothing can be compared.

**Reported, not gated.** The match rate for MEDIUM-confidence events (the detector marks these as
uncorroborated by volume; some are known tick-size artefacts, for example UVSL in 2019). Every
disagreement in either direction is listed:

| Kind | Meaning |
|---|---|
| `RATIO_MISMATCH` | Same instrument and ex-date, factors differ by more than 2.5% |
| `DATE_MISMATCH` | No FMP row on the ex-date, but one within 5 calendar days with a matching factor |
| `LEDGER_ONLY` | A compared ledger event with no FMP counterpart |
| `FMP_ONLY` | An FMP share-count row in the window, for an instrument in our NSE lake, with no ledger event. The note says when the detector could not have seen it (factor between 0.75 and 1.35, or not one of its clean ratios) |

The result is a report. It does not change the ledger (a new ledger version is a human decision),
it does not change the FMP rows (they stay `SINGLE_SOURCE`), and it approves nothing.

## Results

| Measure | Value |
|---|---|
| Window | 2019-08-26 to 2026-09-30 |
| Ledger events / in window | 488 / 488 |
| Compared (HIGH / MEDIUM) | 423 (313 / 110) |
| Matched HIGH | 290 of 313 (92.7%) |
| Matched MEDIUM (not gated) | 106 of 110 (96.4%) |
| FMP rows / share-count rows / share-count rows in window | 1798 / 1796 / 711 |
| FMP-only rows (of which the detector could have seen) | 316 (137) |
| DATE_MISMATCH | 1 |
| FMP_ONLY | 316 |
| LEDGER_ONLY | 22 |
| MATCH | 396 |
| RATIO_MISMATCH | 4 |

### Ledger events not compared

- the instrument has no FMP symbol: 65 — SUVENPHAR 2020-09-25, VISHAL 2020-12-16, HDFCNIFETF 2021-02-17, HDFCSENETF 2021-02-17, KOTAKGOLD 2021-07-22, ICICI500 2021-10-28, BSLSENETFG 2021-11-25, VISHAL 2022-03-10, COSMOFILMS 2022-06-16, MINDAIND 2022-07-07, SONAMCLOCK 2022-07-14, MOLOWVOL 2022-08-11, MOMOMENTUM 2022-08-11, ICICIMOM30 2022-08-12, ICICIBANKN 2022-09-01, ICICITECH 2022-09-01, TDPOWERSYS 2022-10-31, LANCER 2022-12-16, TIPSINDLTD 2023-04-21, UTINIFTETF 2023-09-25, HDFCLOWVOL 2023-10-20, HDFCMID150 2023-10-20, HDFCMOMENT 2023-10-20, HDFCNEXT50 2023-10-20, HDFCNIF100 2023-10-20, KRISHANA 2023-10-25, HDFCNIFBAN 2024-02-02, HDFCNIFIT 2024-02-02, HDFCPVTBAN 2024-02-02, HDFCSENSEX 2024-02-02, AUTOIETF 2024-03-01, LOWVOLIETF 2024-03-01, NV20IETF 2024-03-01, PVTBANIETF 2024-03-01, ALPL30IETF 2024-05-10, MIDCAPIETF 2024-05-10, MIDSELIETF 2024-05-10, NIF100IETF 2024-05-10, QUAL30IETF 2024-05-10, POCL 2024-10-16, AMIORG 2025-04-25, KMEW 2025-12-22, GROWWGOLD 2026-02-06, GROWWSLVR 2026-02-06, QNIFTY 2026-02-13, BANKNIFTY1 2026-02-27, CONS 2026-02-27, MIDCAP 2026-02-27, NV20 2026-02-27, HEALTHADD 2026-07-03, KRISHANA 2026-07-03, MBAPL 2026-07-03, MIDQ50ADD 2026-07-03, MWL 2026-07-10, PSUBANK 2026-07-10, JLHL 2026-07-24, IVZINNIFTY 2026-07-31, KIRLPNU 2026-08-18, TDPOWERSYS 2026-08-24, CORDELIA 2026-08-25, GOLDADD 2026-08-28, SILVERADD 2026-08-28, TCC 2026-09-04, TAALTECH 2026-09-22, AASTHA 2026-09-28

## Disagreements (343)

| Symbol | Ex-date | Kind | Ledger | FMP | Note |
|---|---|---|---|---|---|
| BAFNAPH | 2019-08-26 | FMP_ONLY | — | CONSOLIDATION 1:10, factor 10 on 2019-08-26 | the detector could have seen this move; check the NSE closes on that date |
| BRIGADE | 2019-08-28 | FMP_ONLY | — | SPLIT_OR_BONUS 3:2, factor 0.666667 on 2019-08-28 | the detector could have seen this move; check the NSE closes on that date |
| AARON | 2019-08-29 | FMP_ONLY | — | SPLIT_OR_BONUS 11:10, factor 0.909091 on 2019-08-29 | factor 0.9091 is between 0.75 and 1.35: below the detector's threshold |
| RAJRATAN | 2019-09-11 | FMP_ONLY | — | SPLIT_OR_BONUS 7:3, factor 0.428571 on 2019-09-11 | factor 0.4286 is not one of the detector's clean ratios |
| ASTRAL | 2019-09-16 | FMP_ONLY | — | SPLIT_OR_BONUS 5:4, factor 0.8 on 2019-09-16 | factor 0.8 is between 0.75 and 1.35: below the detector's threshold |
| PATELENG | 2019-09-17 | FMP_ONLY | — | SPLIT_OR_BONUS 329:250, factor 0.759878 on 2019-09-17 | factor 0.7599 is between 0.75 and 1.35: below the detector's threshold |
| HDFCBANK | 2019-09-19 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2019-09-19 | the detector could have seen this move; check the NSE closes on that date |
| AARTIIND | 2019-09-27 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2019-09-27 | the detector could have seen this move; check the NSE closes on that date |
| NITIRAJ | 2019-09-30 | FMP_ONLY | — | SPLIT_OR_BONUS 5:4, factor 0.8 on 2019-09-30 | factor 0.8 is between 0.75 and 1.35: below the detector's threshold |
| TIRUPATIFL | 2019-10-03 | FMP_ONLY | — | SPLIT_OR_BONUS 8:5, factor 0.625 on 2019-10-03 | factor 0.625 is not one of the detector's clean ratios |
| BSHSL | 2019-10-22 | FMP_ONLY | — | SPLIT_OR_BONUS 6:5, factor 0.833333 on 2019-10-22 | factor 0.8333 is between 0.75 and 1.35: below the detector's threshold |
| MCL | 2019-10-22 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2019-10-22 | the detector could have seen this move; check the NSE closes on that date |
| SHANTI | 2019-10-22 | FMP_ONLY | — | SPLIT_OR_BONUS 3:2, factor 0.666667 on 2019-10-22 | the detector could have seen this move; check the NSE closes on that date |
| VAISHALI | 2019-10-25 | FMP_ONLY | — | SPLIT_OR_BONUS 8:5, factor 0.625 on 2019-10-25 | factor 0.625 is not one of the detector's clean ratios |
| PATANJALI | 2019-11-14 | FMP_ONLY | — | CONSOLIDATION 1:100, factor 100 on 2019-11-14 | factor 100 is not one of the detector's clean ratios |
| UNIVASTU | 2019-12-19 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2019-12-19 | the detector could have seen this move; check the NSE closes on that date |
| MMP | 2019-12-30 | FMP_ONLY | — | SPLIT_OR_BONUS 3:2, factor 0.666667 on 2019-12-30 | the detector could have seen this move; check the NSE closes on that date |
| PIRAMALFIN | 2019-12-30 | FMP_ONLY | — | SPLIT_OR_BONUS 128:125, factor 0.976562 on 2019-12-30 | factor 0.9766 is between 0.75 and 1.35: below the detector's threshold |
| VERTOZ | 2020-01-02 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2020-01-02 | the detector could have seen this move; check the NSE closes on that date |
| BAJAJELEC | 2020-02-05 | FMP_ONLY | — | SPLIT_OR_BONUS 41:40, factor 0.97561 on 2020-02-05 | factor 0.9756 is between 0.75 and 1.35: below the detector's threshold |
| BROOKS | 2020-02-11 | FMP_ONLY | — | SPLIT_OR_BONUS 1199:1000, factor 0.834028 on 2020-02-11 | factor 0.834 is between 0.75 and 1.35: below the detector's threshold |
| SILLYMONKS | 2020-02-11 | FMP_ONLY | — | SPLIT_OR_BONUS 11:5, factor 0.454545 on 2020-02-11 | factor 0.4545 is not one of the detector's clean ratios |
| ARROWGREEN | 2020-02-12 | FMP_ONLY | — | SPLIT_OR_BONUS 1073:1000, factor 0.931966 on 2020-02-12 | factor 0.932 is between 0.75 and 1.35: below the detector's threshold |
| RADIOCITY | 2020-03-12 | FMP_ONLY | — | SPLIT_OR_BONUS 5:4, factor 0.8 on 2020-03-12 | factor 0.8 is between 0.75 and 1.35: below the detector's threshold |
| ARVINDFASN | 2020-03-17 | FMP_ONLY | — | SPLIT_OR_BONUS 1313:1000, factor 0.761615 on 2020-03-17 | factor 0.7616 is between 0.75 and 1.35: below the detector's threshold |
| KTKBANK | 2020-03-17 | FMP_ONLY | — | SPLIT_OR_BONUS 11:10, factor 0.909091 on 2020-03-17 | factor 0.9091 is between 0.75 and 1.35: below the detector's threshold |
| AAKASH | 2020-03-26 | FMP_ONLY | — | SPLIT_OR_BONUS 3:2, factor 0.666667 on 2020-03-26 | the detector could have seen this move; check the NSE closes on that date |
| REFEX | 2020-06-16 | FMP_ONLY | — | SPLIT_OR_BONUS 129:125, factor 0.968992 on 2020-06-16 | factor 0.969 is between 0.75 and 1.35: below the detector's threshold |
| MOTOGENFIN | 2020-06-19 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2020-06-19 | the detector could have seen this move; check the NSE closes on that date |
| ABFRL | 2020-06-30 | FMP_ONLY | — | SPLIT_OR_BONUS 507:500, factor 0.986193 on 2020-06-30 | factor 0.9862 is between 0.75 and 1.35: below the detector's threshold |
| MACPOWER | 2020-06-30 | FMP_ONLY | — | SPLIT_OR_BONUS 51:50, factor 0.980392 on 2020-06-30 | factor 0.9804 is between 0.75 and 1.35: below the detector's threshold |
| GTECJAINX | 2020-07-01 | FMP_ONLY | — | SPLIT_OR_BONUS 31:10, factor 0.322581 on 2020-07-01 | factor 0.3226 is not one of the detector's clean ratios |
| PVRINOX | 2020-07-09 | FMP_ONLY | — | SPLIT_OR_BONUS 509:500, factor 0.982318 on 2020-07-09 | factor 0.9823 is between 0.75 and 1.35: below the detector's threshold |
| SHRIRAMFIN | 2020-07-09 | FMP_ONLY | — | SPLIT_OR_BONUS 513:500, factor 0.974659 on 2020-07-09 | factor 0.9747 is between 0.75 and 1.35: below the detector's threshold |
| M&MFIN | 2020-07-22 | LEDGER_ONLY | SPLIT_OR_BONUS price ratio 0.666667 (HIGH) | — | no FMP share-count row for this instrument within 5 days |
| SPENCERS | 2020-07-28 | FMP_ONLY | — | SPLIT_OR_BONUS 1011:1000, factor 0.98912 on 2020-07-28 | factor 0.9891 is between 0.75 and 1.35: below the detector's threshold |
| SATIN | 2020-08-04 | FMP_ONLY | — | SPLIT_OR_BONUS 1067:1000, factor 0.937207 on 2020-08-04 | factor 0.9372 is between 0.75 and 1.35: below the detector's threshold |
| BSHSL | 2020-08-27 | FMP_ONLY | — | SPLIT_OR_BONUS 4:3, factor 0.75 on 2020-08-27 | factor 0.75 is not one of the detector's clean ratios |
| MGEL | 2020-08-31 | FMP_ONLY | — | SPLIT_OR_BONUS 3:2, factor 0.666667 on 2020-08-31 | the detector could have seen this move; check the NSE closes on that date |
| AARON | 2020-09-03 | FMP_ONLY | — | SPLIT_OR_BONUS 21:11, factor 0.52381 on 2020-09-03 | factor 0.5238 is not one of the detector's clean ratios |
| RAJMET | 2020-09-03 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2020-09-03 | the detector could have seen this move; check the NSE closes on that date |
| BANKA | 2020-09-08 | FMP_ONLY | — | SPLIT_OR_BONUS 5:2, factor 0.4 on 2020-09-08 | factor 0.4 is not one of the detector's clean ratios |
| RUSHIL | 2020-09-10 | FMP_ONLY | — | SPLIT_OR_BONUS 229:200, factor 0.873362 on 2020-09-10 | factor 0.8734 is between 0.75 and 1.35: below the detector's threshold |
| DEEPAKFERT | 2020-09-16 | FMP_ONLY | — | SPLIT_OR_BONUS 1031:1000, factor 0.969932 on 2020-09-16 | factor 0.9699 is between 0.75 and 1.35: below the detector's threshold |
| SHRADHA | 2020-09-16 | FMP_ONLY | — | SPLIT_OR_BONUS 21:20, factor 0.952381 on 2020-09-16 | factor 0.9524 is between 0.75 and 1.35: below the detector's threshold |
| EIHOTEL | 2020-09-22 | FMP_ONLY | — | SPLIT_OR_BONUS 1019:1000, factor 0.981354 on 2020-09-22 | factor 0.9814 is between 0.75 and 1.35: below the detector's threshold |
| COHANCE | 2020-09-25 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2020-09-25 | the detector could have seen this move; check the NSE closes on that date |
| WEALTH | 2020-09-25 | FMP_ONLY | — | SPLIT_OR_BONUS 5:3, factor 0.6 on 2020-09-25 | factor 0.6 is not one of the detector's clean ratios |
| SHRENIK | 2020-10-08 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2020-10-08 | the detector could have seen this move; check the NSE closes on that date |
| ZODIAC | 2020-10-08 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2020-10-08 | the detector could have seen this move; check the NSE closes on that date |
| ARVEE | 2020-10-13 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2020-10-13 | the detector could have seen this move; check the NSE closes on that date |
| IRISDOREME | 2020-10-14 | FMP_ONLY | — | SPLIT_OR_BONUS 7:2, factor 0.285714 on 2020-10-14 | factor 0.2857 is not one of the detector's clean ratios |
| ASIANTILES | 2020-11-09 | FMP_ONLY | — | SPLIT_OR_BONUS 5:1, factor 0.2 on 2020-11-09 | the detector could have seen this move; check the NSE closes on that date |
| GLOBAL | 2020-11-12 | FMP_ONLY | — | SPLIT_OR_BONUS 41:10, factor 0.243902 on 2020-11-12 | the detector could have seen this move; check the NSE closes on that date |
| DIGJAMLMTD | 2020-11-19 | FMP_ONLY | — | CONSOLIDATION 333:10000, factor 30.03 on 2020-11-19 | factor 30.03 is not one of the detector's clean ratios |
| SHOPERSTOP | 2020-11-19 | FMP_ONLY | — | SPLIT_OR_BONUS 132:125, factor 0.94697 on 2020-11-19 | factor 0.947 is between 0.75 and 1.35: below the detector's threshold |
| PRICOLLTD | 2020-11-24 | FMP_ONLY | — | SPLIT_OR_BONUS 9:8, factor 0.888889 on 2020-11-24 | factor 0.8889 is between 0.75 and 1.35: below the detector's threshold |
| AKG | 2020-12-07 | FMP_ONLY | — | SPLIT_OR_BONUS 8:5, factor 0.625 on 2020-12-07 | factor 0.625 is not one of the detector's clean ratios |
| HATSUN | 2020-12-09 | FMP_ONLY | — | SPLIT_OR_BONUS 4:3, factor 0.75 on 2020-12-09 | factor 0.75 is not one of the detector's clean ratios |
| SILGO | 2021-01-07 | FMP_ONLY | — | SPLIT_OR_BONUS 5:4, factor 0.8 on 2021-01-07 | factor 0.8 is between 0.75 and 1.35: below the detector's threshold |
| GANGAFORGE | 2021-01-11 | FMP_ONLY | — | SPLIT_OR_BONUS 4:3, factor 0.75 on 2021-01-11 | factor 0.75 is not one of the detector's clean ratios |
| ORTINGLOBE | 2021-01-12 | FMP_ONLY | — | CONSOLIDATION 12:25, factor 2.08333 on 2021-01-12 | factor 2.083 is not one of the detector's clean ratios |
| URJA | 2021-01-14 | FMP_ONLY | — | SPLIT_OR_BONUS 261:250, factor 0.957854 on 2021-01-14 | factor 0.9579 is between 0.75 and 1.35: below the detector's threshold |
| LTF | 2021-01-21 | FMP_ONLY | — | SPLIT_OR_BONUS 43:40, factor 0.930233 on 2021-01-21 | factor 0.9302 is between 0.75 and 1.35: below the detector's threshold |
| EQUIPPP | 2021-02-08 | FMP_ONLY | — | CONSOLIDATION 1:20, factor 20 on 2021-02-08 | the detector could have seen this move; check the NSE closes on that date |
| PATINTLOG | 2021-02-17 | FMP_ONLY | — | SPLIT_OR_BONUS 133:100, factor 0.75188 on 2021-02-17 | factor 0.7519 is between 0.75 and 1.35: below the detector's threshold |
| UNITEDPOLY | 2021-02-17 | FMP_ONLY | — | SPLIT_OR_BONUS 3:1, factor 0.333333 on 2021-02-17 | the detector could have seen this move; check the NSE closes on that date |
| ARVINDFASN | 2021-02-23 | FMP_ONLY | — | SPLIT_OR_BONUS 128:125, factor 0.976562 on 2021-02-23 | factor 0.9766 is between 0.75 and 1.35: below the detector's threshold |
| DIGJAMLMTD | 2021-03-03 | FMP_ONLY | — | CONSOLIDATION 33333:1e+06, factor 30.0003 on 2021-03-03 | factor 30 is not one of the detector's clean ratios |
| SELMC | 2021-03-09 | FMP_ONLY | — | CONSOLIDATION 1:1000, factor 1000 on 2021-03-09 | factor 1000 is not one of the detector's clean ratios |
| AJOONI | 2021-03-10 | FMP_ONLY | — | SPLIT_OR_BONUS 10:9, factor 0.9 on 2021-03-10 | factor 0.9 is between 0.75 and 1.35: below the detector's threshold |
| CCAVENUE | 2021-03-18 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2021-03-18 | the detector could have seen this move; check the NSE closes on that date |
| SIKKO | 2021-03-18 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2021-03-18 | the detector could have seen this move; check the NSE closes on that date |
| KDDL | 2021-03-30 | FMP_ONLY | — | SPLIT_OR_BONUS 1013:1000, factor 0.987167 on 2021-03-30 | factor 0.9872 is between 0.75 and 1.35: below the detector's threshold |
| WEWIN | 2021-03-30 | FMP_ONLY | — | SPLIT_OR_BONUS 3:1, factor 0.333333 on 2021-03-30 | the detector could have seen this move; check the NSE closes on that date |
| LIBAS | 2021-04-06 | FMP_ONLY | — | SPLIT_OR_BONUS 6:5, factor 0.833333 on 2021-04-06 | factor 0.8333 is between 0.75 and 1.35: below the detector's threshold |
| TSFINV | 2021-04-26 | FMP_ONLY | — | SPLIT_OR_BONUS 9:8, factor 0.888889 on 2021-04-26 | factor 0.8889 is between 0.75 and 1.35: below the detector's threshold |
| PAR | 2021-04-27 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2021-04-27 | the detector could have seen this move; check the NSE closes on that date |
| VIKASLIFE | 2021-05-20 | FMP_ONLY | — | SPLIT_OR_BONUS 23:20, factor 0.869565 on 2021-05-20 | factor 0.8696 is between 0.75 and 1.35: below the detector's threshold |
| KSOLVES | 2021-06-04 | FMP_ONLY | — | SPLIT_OR_BONUS 4:1, factor 0.25 on 2021-06-04 | the detector could have seen this move; check the NSE closes on that date |
| VIKASECO | 2021-06-09 | FMP_ONLY | — | SPLIT_OR_BONUS 279:200, factor 0.716846 on 2021-06-09 | factor 0.7168 is not one of the detector's clean ratios |
| MICEL | 2021-06-24 | FMP_ONLY | — | CONSOLIDATION 1:4, factor 4 on 2021-06-24 | the detector could have seen this move; check the NSE closes on that date |
| SIGMAADV | 2021-07-12 | FMP_ONLY | — | SPLIT_OR_BONUS 593:500, factor 0.84317 on 2021-07-12 | factor 0.8432 is between 0.75 and 1.35: below the detector's threshold |
| VEEDOL | 2021-07-26 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2021-07-26 | the detector could have seen this move; check the NSE closes on that date |
| ABMINTLLTD | 2021-07-27 | FMP_ONLY | — | CONSOLIDATION 4:5, factor 1.25 on 2021-07-27 | factor 1.25 is between 0.75 and 1.35: below the detector's threshold |
| MAANALU | 2021-08-02 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2021-08-02 | the detector could have seen this move; check the NSE closes on that date |
| GLOBE | 2021-08-03 | FMP_ONLY | — | SPLIT_OR_BONUS 3:1, factor 0.333333 on 2021-08-03 | the detector could have seen this move; check the NSE closes on that date |
| KSHITIJPOL | 2021-08-13 | FMP_ONLY | — | CONSOLIDATION 1.16667e+06:5e+06, factor 4.28571 on 2021-08-13 | factor 4.286 is not one of the detector's clean ratios |
| BCG | 2021-08-18 | FMP_ONLY | — | SPLIT_OR_BONUS 5:4, factor 0.8 on 2021-08-18 | factor 0.8 is between 0.75 and 1.35: below the detector's threshold |
| 3IINFOLTD | 2021-08-30 | FMP_ONLY | — | CONSOLIDATION 1:10, factor 10 on 2021-08-30 | the detector could have seen this move; check the NSE closes on that date |
| MITTAL | 2021-08-31 | FMP_ONLY | — | SPLIT_OR_BONUS 11:10, factor 0.909091 on 2021-08-31 | factor 0.9091 is between 0.75 and 1.35: below the detector's threshold |
| RAJMET | 2021-09-02 | FMP_ONLY | — | SPLIT_OR_BONUS 3:2, factor 0.666667 on 2021-09-02 | the detector could have seen this move; check the NSE closes on that date |
| KSOLVES | 2021-09-06 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2021-09-06 | the detector could have seen this move; check the NSE closes on that date |
| ASIANTILES | 2021-09-08 | FMP_ONLY | — | SPLIT_OR_BONUS 1183:1000, factor 0.845309 on 2021-09-08 | factor 0.8453 is between 0.75 and 1.35: below the detector's threshold |
| VISHWARAJ | 2021-09-08 | FMP_ONLY | — | SPLIT_OR_BONUS 5:1, factor 0.2 on 2021-09-08 | the detector could have seen this move; check the NSE closes on that date |
| KESORAMIND | 2021-09-16 | FMP_ONLY | — | SPLIT_OR_BONUS 146:125, factor 0.856164 on 2021-09-16 | factor 0.8562 is between 0.75 and 1.35: below the detector's threshold |
| RPPINFRA | 2021-09-17 | FMP_ONLY | — | SPLIT_OR_BONUS 53:40, factor 0.754717 on 2021-09-17 | factor 0.7547 is between 0.75 and 1.35: below the detector's threshold |
| LIBAS | 2021-09-21 | FMP_ONLY | — | SPLIT_OR_BONUS 6:5, factor 0.833333 on 2021-09-21 | factor 0.8333 is between 0.75 and 1.35: below the detector's threshold |
| BHARTIARTL | 2021-09-27 | FMP_ONLY | — | SPLIT_OR_BONUS 509:500, factor 0.982318 on 2021-09-27 | factor 0.9823 is between 0.75 and 1.35: below the detector's threshold |
| ACEINTEG | 2021-10-07 | FMP_ONLY | — | SPLIT_OR_BONUS 3:2, factor 0.666667 on 2021-10-07 | the detector could have seen this move; check the NSE closes on that date |
| HECPROJECT | 2021-10-07 | FMP_ONLY | — | SPLIT_OR_BONUS 5:1, factor 0.2 on 2021-10-07 | the detector could have seen this move; check the NSE closes on that date |
| TIRUPATIFL | 2021-10-07 | FMP_ONLY | — | SPLIT_OR_BONUS 7:4, factor 0.571429 on 2021-10-07 | factor 0.5714 is not one of the detector's clean ratios |
| DCMSRIND | 2021-10-08 | FMP_ONLY | — | SPLIT_OR_BONUS 5:1, factor 0.2 on 2021-10-08 | the detector could have seen this move; check the NSE closes on that date |
| THEJO | 2021-10-12 | FMP_ONLY | — | SPLIT_OR_BONUS 3:1, factor 0.333333 on 2021-10-12 | the detector could have seen this move; check the NSE closes on that date |
| CROWN | 2021-10-18 | FMP_ONLY | — | SPLIT_OR_BONUS 5:1, factor 0.2 on 2021-10-18 | the detector could have seen this move; check the NSE closes on that date |
| PRITI | 2021-10-20 | FMP_ONLY | — | SPLIT_OR_BONUS 4:1, factor 0.25 on 2021-10-20 | the detector could have seen this move; check the NSE closes on that date |
| DEVIT | 2021-10-21 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2021-10-21 | the detector could have seen this move; check the NSE closes on that date |
| TEXRAIL | 2021-10-21 | FMP_ONLY | — | SPLIT_OR_BONUS 1101:1000, factor 0.908265 on 2021-10-21 | factor 0.9083 is between 0.75 and 1.35: below the detector's threshold |
| RAJRILTD | 2021-10-25 | FMP_ONLY | — | CONSOLIDATION 1:100, factor 100 on 2021-10-25 | factor 100 is not one of the detector's clean ratios |
| GPIL | 2021-10-26 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2021-10-26 | the detector could have seen this move; check the NSE closes on that date |
| BHARATGEAR | 2021-10-28 | FMP_ONLY | — | SPLIT_OR_BONUS 1037:1000, factor 0.96432 on 2021-10-28 | factor 0.9643 is between 0.75 and 1.35: below the detector's threshold |
| VIKASLIFE | 2021-10-29 | FMP_ONLY | — | SPLIT_OR_BONUS 521:500, factor 0.959693 on 2021-10-29 | factor 0.9597 is between 0.75 and 1.35: below the detector's threshold |
| INDHOTEL | 2021-11-11 | FMP_ONLY | — | SPLIT_OR_BONUS 1031:1000, factor 0.969932 on 2021-11-11 | factor 0.9699 is between 0.75 and 1.35: below the detector's threshold |
| SSWL | 2021-11-18 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2021-11-18 | the detector could have seen this move; check the NSE closes on that date |
| VIKASECO | 2021-11-24 | FMP_ONLY | — | SPLIT_OR_BONUS 231:200, factor 0.865801 on 2021-11-24 | factor 0.8658 is between 0.75 and 1.35: below the detector's threshold |
| SHIVAMAUTO | 2021-12-09 | FMP_ONLY | — | SPLIT_OR_BONUS 537:500, factor 0.931099 on 2021-12-09 | factor 0.9311 is between 0.75 and 1.35: below the detector's threshold |
| BEARDSELL | 2021-12-16 | FMP_ONLY | — | SPLIT_OR_BONUS 107:100, factor 0.934579 on 2021-12-16 | factor 0.9346 is between 0.75 and 1.35: below the detector's threshold |
| MICEL | 2021-12-20 | FMP_ONLY | — | CONSOLIDATION 1:4, factor 4 on 2021-12-20 | the detector could have seen this move; check the NSE closes on that date |
| BOHRAIND | 2021-12-30 | FMP_ONLY | — | CONSOLIDATION 1:20, factor 20 on 2021-12-30 | the detector could have seen this move; check the NSE closes on that date |
| DCI | 2022-01-10 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2022-01-10 | the detector could have seen this move; check the NSE closes on that date |
| ONEPOINT | 2022-01-18 | FMP_ONLY | — | SPLIT_OR_BONUS 5:1, factor 0.2 on 2022-01-18 | the detector could have seen this move; check the NSE closes on that date |
| AURIGROW | 2022-01-20 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2022-01-20 | the detector could have seen this move; check the NSE closes on that date |
| AVROIND | 2022-01-27 | FMP_ONLY | — | SPLIT_OR_BONUS 31:10, factor 0.322581 on 2022-01-27 | factor 0.3226 is not one of the detector's clean ratios |
| ESSENTIA | 2022-02-03 | FMP_ONLY | — | SPLIT_OR_BONUS 3:1, factor 0.333333 on 2022-02-03 | the detector could have seen this move; check the NSE closes on that date |
| CROWN | 2022-02-08 | FMP_ONLY | — | SPLIT_OR_BONUS 5:1, factor 0.2 on 2022-02-08 | the detector could have seen this move; check the NSE closes on that date |
| DEVIT | 2022-02-15 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2022-02-15 | the detector could have seen this move; check the NSE closes on that date |
| NRL | 2022-02-22 | FMP_ONLY | — | SPLIT_OR_BONUS 11:10, factor 0.909091 on 2022-02-22 | factor 0.9091 is between 0.75 and 1.35: below the detector's threshold |
| SBC | 2022-02-22 | FMP_ONLY | — | SPLIT_OR_BONUS 10:1, factor 0.1 on 2022-02-22 | the detector could have seen this move; check the NSE closes on that date |
| PRITI | 2022-03-02 | FMP_ONLY | — | SPLIT_OR_BONUS 4:1, factor 0.25 on 2022-03-02 | the detector could have seen this move; check the NSE closes on that date |
| WOCKPHARMA | 2022-03-08 | FMP_ONLY | — | SPLIT_OR_BONUS 217:200, factor 0.921659 on 2022-03-08 | factor 0.9217 is between 0.75 and 1.35: below the detector's threshold |
| CCAVENUE | 2022-03-14 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2022-03-14 | the detector could have seen this move; check the NSE closes on that date |
| RAJRATAN | 2022-03-15 | FMP_ONLY | — | SPLIT_OR_BONUS 5:1, factor 0.2 on 2022-03-15 | the detector could have seen this move; check the NSE closes on that date |
| DRCSYSTEMS | 2022-03-16 | FMP_ONLY | — | SPLIT_OR_BONUS 10:1, factor 0.1 on 2022-03-16 | the detector could have seen this move; check the NSE closes on that date |
| AURIGROW | 2022-03-24 | FMP_ONLY | — | SPLIT_OR_BONUS 10:1, factor 0.1 on 2022-03-24 | the detector could have seen this move; check the NSE closes on that date |
| VCL | 2022-03-28 | FMP_ONLY | — | SPLIT_OR_BONUS 5:1, factor 0.2 on 2022-03-28 | the detector could have seen this move; check the NSE closes on that date |
| BHAGCHEM | 2022-04-07 | FMP_ONLY | — | SPLIT_OR_BONUS 1141:1000, factor 0.876424 on 2022-04-07 | factor 0.8764 is between 0.75 and 1.35: below the detector's threshold |
| ASIANTILES | 2022-04-11 | FMP_ONLY | — | SPLIT_OR_BONUS 1337:1000, factor 0.747943 on 2022-04-11 | factor 0.7479 is not one of the detector's clean ratios |
| AURUM | 2022-04-12 | FMP_ONLY | — | SPLIT_OR_BONUS 343:250, factor 0.728863 on 2022-04-12 | factor 0.7289 is not one of the detector's clean ratios |
| DUCON | 2022-04-18 | FMP_ONLY | — | SPLIT_OR_BONUS 11:10, factor 0.909091 on 2022-04-18 | factor 0.9091 is between 0.75 and 1.35: below the detector's threshold |
| ESSENTIA | 2022-05-09 | FMP_ONLY | — | SPLIT_OR_BONUS 529:500, factor 0.94518 on 2022-05-09 | factor 0.9452 is between 0.75 and 1.35: below the detector's threshold |
| VINNY | 2022-05-26 | FMP_ONLY | — | SPLIT_OR_BONUS 11:10, factor 0.909091 on 2022-05-26 | factor 0.9091 is between 0.75 and 1.35: below the detector's threshold |
| COSMOFIRST | 2022-06-16 | FMP_ONLY | — | SPLIT_OR_BONUS 3:2, factor 0.666667 on 2022-06-16 | the detector could have seen this move; check the NSE closes on that date |
| OSIAHYPER | 2022-06-20 | FMP_ONLY | — | SPLIT_OR_BONUS 8:5, factor 0.625 on 2022-06-20 | factor 0.625 is not one of the detector's clean ratios |
| NAVKARURB | 2022-06-23 | FMP_ONLY | — | SPLIT_OR_BONUS 5:1, factor 0.2 on 2022-06-23 | the detector could have seen this move; check the NSE closes on that date |
| WAAREEINDO | 2022-06-27 | FMP_ONLY | — | CONSOLIDATION 1:100, factor 100 on 2022-06-27 | factor 100 is not one of the detector's clean ratios |
| XPROINDIA | 2022-07-01 | FMP_ONLY | — | SPLIT_OR_BONUS 3:2, factor 0.666667 on 2022-07-01 | the detector could have seen this move; check the NSE closes on that date |
| UNOMINDA | 2022-07-07 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2022-07-07 | the detector could have seen this move; check the NSE closes on that date |
| URAVIDEF | 2022-07-11 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2022-07-11 | the detector could have seen this move; check the NSE closes on that date |
| SONAMLTD | 2022-07-14 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2022-07-14 | the detector could have seen this move; check the NSE closes on that date |
| MAXIND | 2022-07-26 | FMP_ONLY | — | CONSOLIDATION 4:5, factor 1.25 on 2022-07-26 | factor 1.25 is between 0.75 and 1.35: below the detector's threshold |
| RECLTD | 2022-08-17 | FMP_ONLY | — | SPLIT_OR_BONUS 4:3, factor 0.75 on 2022-08-17 | factor 0.75 is not one of the detector's clean ratios |
| COASTCORP | 2022-08-25 | FMP_ONLY | — | SPLIT_OR_BONUS 527:500, factor 0.948767 on 2022-08-25 | factor 0.9488 is between 0.75 and 1.35: below the detector's threshold |
| KRITIKA | 2022-08-29 | FMP_ONLY | — | SPLIT_OR_BONUS 5:1, factor 0.2 on 2022-08-29 | the detector could have seen this move; check the NSE closes on that date |
| ATALREAL | 2022-09-01 | FMP_ONLY | — | SPLIT_OR_BONUS 3:1, factor 0.333333 on 2022-09-01 | the detector could have seen this move; check the NSE closes on that date |
| PAVNAIND | 2022-09-05 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2022-09-05 | the detector could have seen this move; check the NSE closes on that date |
| DANGEE | 2022-09-06 | FMP_ONLY | — | SPLIT_OR_BONUS 10:1, factor 0.1 on 2022-09-06 | the detector could have seen this move; check the NSE closes on that date |
| SONATSOFTW | 2022-09-08 | FMP_ONLY | — | SPLIT_OR_BONUS 4:3, factor 0.75 on 2022-09-08 | factor 0.75 is not one of the detector's clean ratios |
| AAATECH | 2022-09-13 | FMP_ONLY | — | SPLIT_OR_BONUS 3:2, factor 0.666667 on 2022-09-13 | the detector could have seen this move; check the NSE closes on that date |
| BAJAJFINSV | 2022-09-13 | RATIO_MISMATCH | SPLIT_OR_BONUS price ratio 0.5 (MEDIUM) | SPLIT_OR_BONUS 5:1, factor 0.2 on 2022-09-13 | same ex-date, factors differ by more than 2.5% |
| DIACABS | 2022-09-14 | FMP_ONLY | — | CONSOLIDATION 1:100, factor 100 on 2022-09-14 | factor 100 is not one of the detector's clean ratios |
| LIBAS | 2022-09-15 | FMP_ONLY | — | SPLIT_OR_BONUS 44:41, factor 0.931818 on 2022-09-15 | factor 0.9318 is between 0.75 and 1.35: below the detector's threshold |
| BTML | 2022-09-23 | FMP_ONLY | — | SPLIT_OR_BONUS 5:1, factor 0.2 on 2022-09-23 | the detector could have seen this move; check the NSE closes on that date |
| LANDSMILL | 2022-09-28 | FMP_ONLY | — | SPLIT_OR_BONUS 10:1, factor 0.1 on 2022-09-28 | the detector could have seen this move; check the NSE closes on that date |
| SUZLON | 2022-10-03 | FMP_ONLY | — | SPLIT_OR_BONUS 1089:1000, factor 0.918274 on 2022-10-03 | factor 0.9183 is between 0.75 and 1.35: below the detector's threshold |
| AHLEAST | 2022-10-06 | FMP_ONLY | — | SPLIT_OR_BONUS 3:2, factor 0.666667 on 2022-10-06 | the detector could have seen this move; check the NSE closes on that date |
| RUCHIRA | 2022-10-10 | FMP_ONLY | — | SPLIT_OR_BONUS 11:10, factor 0.909091 on 2022-10-10 | factor 0.9091 is between 0.75 and 1.35: below the detector's threshold |
| SIGMA | 2022-10-10 | FMP_ONLY | — | SPLIT_OR_BONUS 5:2, factor 0.4 on 2022-10-10 | factor 0.4 is not one of the detector's clean ratios |
| SVLL | 2022-10-11 | FMP_ONLY | — | SPLIT_OR_BONUS 3:2, factor 0.666667 on 2022-10-11 | the detector could have seen this move; check the NSE closes on that date |
| LATTEYS | 2022-10-12 | FMP_ONLY | — | SPLIT_OR_BONUS 5:2, factor 0.4 on 2022-10-12 | factor 0.4 is not one of the detector's clean ratios |
| SECMARK | 2022-10-12 | FMP_ONLY | — | SPLIT_OR_BONUS 5:2, factor 0.4 on 2022-10-12 | factor 0.4 is not one of the detector's clean ratios |
| SUVEN | 2022-10-17 | FMP_ONLY | — | SPLIT_OR_BONUS 217:200, factor 0.921659 on 2022-10-17 | factor 0.9217 is between 0.75 and 1.35: below the detector's threshold |
| HILTON | 2022-10-20 | FMP_ONLY | — | SPLIT_OR_BONUS 1063:1000, factor 0.940734 on 2022-10-20 | factor 0.9407 is between 0.75 and 1.35: below the detector's threshold |
| KSHITIJPOL | 2022-10-27 | FMP_ONLY | — | SPLIT_OR_BONUS 5:1, factor 0.2 on 2022-10-27 | the detector could have seen this move; check the NSE closes on that date |
| TFL | 2022-11-04 | FMP_ONLY | — | SPLIT_OR_BONUS 109:100, factor 0.917431 on 2022-11-04 | factor 0.9174 is between 0.75 and 1.35: below the detector's threshold |
| COMPINFO | 2022-11-14 | FMP_ONLY | — | SPLIT_OR_BONUS 517:500, factor 0.967118 on 2022-11-14 | factor 0.9671 is between 0.75 and 1.35: below the detector's threshold |
| EASEMYTRIP | 2022-11-21 | FMP_ONLY | — | SPLIT_OR_BONUS 4:1, factor 0.25 on 2022-11-21 | the detector could have seen this move; check the NSE closes on that date |
| AJOONI | 2022-11-25 | FMP_ONLY | — | SPLIT_OR_BONUS 567:500, factor 0.881834 on 2022-11-25 | factor 0.8818 is between 0.75 and 1.35: below the detector's threshold |
| HATSUN | 2022-12-07 | FMP_ONLY | — | SPLIT_OR_BONUS 509:500, factor 0.982318 on 2022-12-07 | factor 0.9823 is between 0.75 and 1.35: below the detector's threshold |
| APCL | 2022-12-16 | FMP_ONLY | — | SPLIT_OR_BONUS 133:125, factor 0.93985 on 2022-12-16 | factor 0.9398 is between 0.75 and 1.35: below the detector's threshold |
| SHALBY | 2022-12-22 | FMP_ONLY | — | SPLIT_OR_BONUS 6:5, factor 0.833333 on 2022-12-22 | factor 0.8333 is between 0.75 and 1.35: below the detector's threshold |
| NRL | 2022-12-23 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2022-12-23 | the detector could have seen this move; check the NSE closes on that date |
| JETFREIGHT | 2023-01-11 | FMP_ONLY | — | SPLIT_OR_BONUS 579:500, factor 0.863558 on 2023-01-11 | factor 0.8636 is between 0.75 and 1.35: below the detector's threshold |
| INDOWIND | 2023-01-13 | FMP_ONLY | — | SPLIT_OR_BONUS 134:125, factor 0.932836 on 2023-01-13 | factor 0.9328 is between 0.75 and 1.35: below the detector's threshold |
| AARTISURF | 2023-01-17 | FMP_ONLY | — | SPLIT_OR_BONUS 203:200, factor 0.985222 on 2023-01-17 | factor 0.9852 is between 0.75 and 1.35: below the detector's threshold |
| MKPL | 2023-02-03 | FMP_ONLY | — | SPLIT_OR_BONUS 3:1, factor 0.333333 on 2023-02-03 | the detector could have seen this move; check the NSE closes on that date |
| PATELENG | 2023-02-06 | FMP_ONLY | — | SPLIT_OR_BONUS 549:500, factor 0.910747 on 2023-02-06 | factor 0.9107 is between 0.75 and 1.35: below the detector's threshold |
| ROML | 2023-02-09 | FMP_ONLY | — | SPLIT_OR_BONUS 683:500, factor 0.732064 on 2023-02-09 | factor 0.7321 is not one of the detector's clean ratios |
| LATTEYS | 2023-02-10 | FMP_ONLY | — | SPLIT_OR_BONUS 5:1, factor 0.2 on 2023-02-10 | the detector could have seen this move; check the NSE closes on that date |
| MITTAL | 2023-02-13 | FMP_ONLY | — | SPLIT_OR_BONUS 539:500, factor 0.927644 on 2023-02-13 | factor 0.9276 is between 0.75 and 1.35: below the detector's threshold |
| CGCL | 2023-02-17 | FMP_ONLY | — | SPLIT_OR_BONUS 1057:1000, factor 0.946074 on 2023-02-17 | factor 0.9461 is between 0.75 and 1.35: below the detector's threshold |
| DOLPHIN | 2023-02-24 | FMP_ONLY | — | CONSOLIDATION 1:80, factor 80 on 2023-02-24 | factor 80 is not one of the detector's clean ratios |
| VINNY | 2023-02-24 | FMP_ONLY | — | SPLIT_OR_BONUS 23:10, factor 0.434783 on 2023-02-24 | factor 0.4348 is not one of the detector's clean ratios |
| ACL | 2023-03-03 | FMP_ONLY | — | CONSOLIDATION 1:20, factor 20 on 2023-03-03 | the detector could have seen this move; check the NSE closes on that date |
| PNBHOUSING | 2023-04-05 | FMP_ONLY | — | SPLIT_OR_BONUS 1207:1000, factor 0.8285 on 2023-04-05 | factor 0.8285 is between 0.75 and 1.35: below the detector's threshold |
| MUFIN | 2023-04-13 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2023-04-13 | the detector could have seen this move; check the NSE closes on that date |
| RUSHIL | 2023-04-13 | FMP_ONLY | — | SPLIT_OR_BONUS 563:500, factor 0.888099 on 2023-04-13 | factor 0.8881 is between 0.75 and 1.35: below the detector's threshold |
| TPHQ | 2023-04-18 | FMP_ONLY | — | SPLIT_OR_BONUS 1421:1000, factor 0.70373 on 2023-04-18 | factor 0.7037 is not one of the detector's clean ratios |
| TIPSMUSIC | 2023-04-21 | FMP_ONLY | — | SPLIT_OR_BONUS 10:1, factor 0.1 on 2023-04-21 | the detector could have seen this move; check the NSE closes on that date |
| GOYALALUM | 2023-04-25 | FMP_ONLY | — | SPLIT_OR_BONUS 10:1, factor 0.1 on 2023-04-25 | the detector could have seen this move; check the NSE closes on that date |
| SHREERAMA | 2023-05-30 | FMP_ONLY | — | SPLIT_OR_BONUS 1141:1000, factor 0.876424 on 2023-05-30 | factor 0.8764 is between 0.75 and 1.35: below the detector's threshold |
| DIL | 2023-06-01 | FMP_ONLY | — | SPLIT_OR_BONUS 1031:1000, factor 0.969932 on 2023-06-01 | factor 0.9699 is between 0.75 and 1.35: below the detector's threshold |
| NECCLTD | 2023-06-02 | FMP_ONLY | — | SPLIT_OR_BONUS 1079:1000, factor 0.926784 on 2023-06-02 | factor 0.9268 is between 0.75 and 1.35: below the detector's threshold |
| GULPOLY | 2023-06-21 | FMP_ONLY | — | SPLIT_OR_BONUS 6:5, factor 0.833333 on 2023-06-21 | factor 0.8333 is between 0.75 and 1.35: below the detector's threshold |
| AKI | 2023-06-22 | FMP_ONLY | — | SPLIT_OR_BONUS 5:1, factor 0.2 on 2023-06-22 | the detector could have seen this move; check the NSE closes on that date |
| DDEVPLSTIK | 2023-06-30 | FMP_ONLY | — | SPLIT_OR_BONUS 11:10, factor 0.909091 on 2023-06-30 | factor 0.9091 is between 0.75 and 1.35: below the detector's threshold |
| SADHNANIQ | 2023-07-05 | FMP_ONLY | — | SPLIT_OR_BONUS 11:9, factor 0.818182 on 2023-07-05 | factor 0.8182 is between 0.75 and 1.35: below the detector's threshold |
| SRPL | 2023-07-06 | FMP_ONLY | — | SPLIT_OR_BONUS 6:5, factor 0.833333 on 2023-07-06 | factor 0.8333 is between 0.75 and 1.35: below the detector's threshold |
| MUFIN | 2023-07-07 | FMP_ONLY | — | SPLIT_OR_BONUS 3:1, factor 0.333333 on 2023-07-07 | the detector could have seen this move; check the NSE closes on that date |
| APTECHT | 2023-07-14 | FMP_ONLY | — | SPLIT_OR_BONUS 7:5, factor 0.714286 on 2023-07-14 | factor 0.7143 is not one of the detector's clean ratios |
| NDRAUTO | 2023-07-24 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2023-07-24 | the detector could have seen this move; check the NSE closes on that date |
| VCL | 2023-07-24 | FMP_ONLY | — | SPLIT_OR_BONUS 263:250, factor 0.95057 on 2023-07-24 | factor 0.9506 is between 0.75 and 1.35: below the detector's threshold |
| MAANALU | 2023-07-27 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2023-07-27 | the detector could have seen this move; check the NSE closes on that date |
| SERVOTECH | 2023-07-28 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2023-07-28 | the detector could have seen this move; check the NSE closes on that date |
| AKSHAR | 2023-07-31 | FMP_ONLY | — | SPLIT_OR_BONUS 10:1, factor 0.1 on 2023-07-31 | the detector could have seen this move; check the NSE closes on that date |
| PPLPHARMA | 2023-08-02 | FMP_ONLY | — | SPLIT_OR_BONUS 1023:1000, factor 0.977517 on 2023-08-02 | factor 0.9775 is between 0.75 and 1.35: below the detector's threshold |
| EFCIL | 2023-08-18 | FMP_ONLY | — | SPLIT_OR_BONUS 5:1, factor 0.2 on 2023-08-18 | the detector could have seen this move; check the NSE closes on that date |
| GREENPOWER | 2023-08-18 | FMP_ONLY | — | SPLIT_OR_BONUS 543:500, factor 0.92081 on 2023-08-18 | factor 0.9208 is between 0.75 and 1.35: below the detector's threshold |
| NGIL | 2023-09-05 | FMP_ONLY | — | SPLIT_OR_BONUS 511:500, factor 0.978474 on 2023-09-05 | factor 0.9785 is between 0.75 and 1.35: below the detector's threshold |
| SARVESHWAR | 2023-09-15 | FMP_ONLY | — | SPLIT_OR_BONUS 3:1, factor 0.333333 on 2023-09-15 | the detector could have seen this move; check the NSE closes on that date |
| PFC | 2023-09-21 | FMP_ONLY | — | SPLIT_OR_BONUS 5:4, factor 0.8 on 2023-09-21 | factor 0.8 is between 0.75 and 1.35: below the detector's threshold |
| BERGEPAINT | 2023-09-22 | FMP_ONLY | — | SPLIT_OR_BONUS 6:5, factor 0.833333 on 2023-09-22 | factor 0.8333 is between 0.75 and 1.35: below the detector's threshold |
| BHANDARI | 2023-09-22 | FMP_ONLY | — | SPLIT_OR_BONUS 259:250, factor 0.965251 on 2023-09-22 | factor 0.9653 is between 0.75 and 1.35: below the detector's threshold |
| GEEKAYWIRE | 2023-10-23 | FMP_ONLY | — | SPLIT_OR_BONUS 5:1, factor 0.2 on 2023-10-23 | the detector could have seen this move; check the NSE closes on that date |
| UEL | 2023-11-03 | FMP_ONLY | — | CONSOLIDATION 3:2000, factor 666.667 on 2023-11-03 | factor 666.7 is not one of the detector's clean ratios |
| DPWIRES | 2023-11-08 | FMP_ONLY | — | SPLIT_OR_BONUS 8:7, factor 0.875 on 2023-11-08 | factor 0.875 is between 0.75 and 1.35: below the detector's threshold |
| HINDCON | 2023-11-10 | FMP_ONLY | — | SPLIT_OR_BONUS 5:1, factor 0.2 on 2023-11-10 | the detector could have seen this move; check the NSE closes on that date |
| ATALREAL | 2023-11-16 | FMP_ONLY | — | SPLIT_OR_BONUS 5:1, factor 0.2 on 2023-11-16 | the detector could have seen this move; check the NSE closes on that date |
| LLOYDSENGG | 2023-12-14 | FMP_ONLY | — | SPLIT_OR_BONUS 1039:1000, factor 0.962464 on 2023-12-14 | factor 0.9625 is between 0.75 and 1.35: below the detector's threshold |
| TPHQ | 2023-12-14 | FMP_ONLY | — | SPLIT_OR_BONUS 10:1, factor 0.1 on 2023-12-14 | the detector could have seen this move; check the NSE closes on that date |
| KRITIKA | 2023-12-19 | FMP_ONLY | — | SPLIT_OR_BONUS 3:1, factor 0.333333 on 2023-12-19 | the detector could have seen this move; check the NSE closes on that date |
| AXITA | 2023-12-22 | FMP_ONLY | — | SPLIT_OR_BONUS 4:3, factor 0.75 on 2023-12-22 | factor 0.75 is not one of the detector's clean ratios |
| PGIL | 2024-01-05 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2024-01-05 | the detector could have seen this move; check the NSE closes on that date |
| ESSENTIA | 2024-01-11 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2024-01-11 | the detector could have seen this move; check the NSE closes on that date |
| KAUSHALYA | 2024-01-12 | FMP_ONLY | — | CONSOLIDATION 1:100, factor 100 on 2024-01-12 | factor 100 is not one of the detector's clean ratios |
| NEWGEN | 2024-01-12 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2024-01-12 | the detector could have seen this move; check the NSE closes on that date |
| SKIPPER | 2024-01-12 | FMP_ONLY | — | SPLIT_OR_BONUS 1023:1000, factor 0.977517 on 2024-01-12 | factor 0.9775 is between 0.75 and 1.35: below the detector's threshold |
| ADROITINFO | 2024-01-19 | FMP_ONLY | — | SPLIT_OR_BONUS 359:250, factor 0.696379 on 2024-01-19 | factor 0.6964 is not one of the detector's clean ratios |
| AQYLON | 2024-01-24 | FMP_ONLY | — | CONSOLIDATION 1:100, factor 100 on 2024-01-24 | factor 100 is not one of the detector's clean ratios |
| DOLPHIN | 2024-01-25 | FMP_ONLY | — | SPLIT_OR_BONUS 10:1, factor 0.1 on 2024-01-25 | the detector could have seen this move; check the NSE closes on that date |
| MAGNUM | 2024-01-25 | FMP_ONLY | — | SPLIT_OR_BONUS 1047:1000, factor 0.95511 on 2024-01-25 | factor 0.9551 is between 0.75 and 1.35: below the detector's threshold |
| SAMMAANCAP | 2024-02-01 | FMP_ONLY | — | SPLIT_OR_BONUS 1121:1000, factor 0.892061 on 2024-02-01 | factor 0.8921 is between 0.75 and 1.35: below the detector's threshold |
| NPST | 2024-02-02 | FMP_ONLY | — | SPLIT_OR_BONUS 3:1, factor 0.333333 on 2024-02-02 | the detector could have seen this move; check the NSE closes on that date |
| OSWALSEEDS | 2024-02-02 | FMP_ONLY | — | SPLIT_OR_BONUS 6:5, factor 0.833333 on 2024-02-02 | factor 0.8333 is between 0.75 and 1.35: below the detector's threshold |
| AKSHAR | 2024-02-15 | FMP_ONLY | — | SPLIT_OR_BONUS 6:5, factor 0.833333 on 2024-02-15 | factor 0.8333 is between 0.75 and 1.35: below the detector's threshold |
| DRCSYSTEMS | 2024-02-27 | FMP_ONLY | — | SPLIT_OR_BONUS 3:1, factor 0.333333 on 2024-02-27 | the detector could have seen this move; check the NSE closes on that date |
| CGCL | 2024-03-05 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2024-03-05 | the detector could have seen this move; check the NSE closes on that date |
| BALKRISHNA | 2024-03-15 | FMP_ONLY | — | SPLIT_OR_BONUS 1453:1000, factor 0.688231 on 2024-03-15 | factor 0.6882 is not one of the detector's clean ratios |
| HCC | 2024-03-15 | FMP_ONLY | — | SPLIT_OR_BONUS 1041:1000, factor 0.960615 on 2024-03-15 | factor 0.9606 is between 0.75 and 1.35: below the detector's threshold |
| MKPL | 2024-03-15 | FMP_ONLY | — | SPLIT_OR_BONUS 3:1, factor 0.333333 on 2024-03-15 | the detector could have seen this move; check the NSE closes on that date |
| JYOTISTRUC | 2024-03-21 | FMP_ONLY | — | SPLIT_OR_BONUS 1051:1000, factor 0.951475 on 2024-03-21 | factor 0.9515 is between 0.75 and 1.35: below the detector's threshold |
| TIL | 2024-03-26 | FMP_ONLY | — | SPLIT_OR_BONUS 3619:1000, factor 0.276319 on 2024-03-26 | factor 0.2763 is not one of the detector's clean ratios |
| LAL | 2024-03-28 | FMP_ONLY | — | SPLIT_OR_BONUS 17:11, factor 0.647059 on 2024-03-28 | factor 0.6471 is not one of the detector's clean ratios |
| CUPID | 2024-04-04 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2024-04-04 | the detector could have seen this move; check the NSE closes on that date |
| IIFL | 2024-04-23 | FMP_ONLY | — | SPLIT_OR_BONUS 1029:1000, factor 0.971817 on 2024-04-23 | factor 0.9718 is between 0.75 and 1.35: below the detector's threshold |
| FMCGIETF | 2024-05-10 | LEDGER_ONLY | SPLIT_OR_BONUS price ratio 0.1 (HIGH) | — | no FMP share-count row for this instrument within 5 days |
| KEEPLEARN | 2024-05-15 | FMP_ONLY | — | SPLIT_OR_BONUS 1581:1000, factor 0.632511 on 2024-05-15 | factor 0.6325 is not one of the detector's clean ratios |
| SOLARA | 2024-05-15 | FMP_ONLY | — | SPLIT_OR_BONUS 217:200, factor 0.921659 on 2024-05-15 | factor 0.9217 is between 0.75 and 1.35: below the detector's threshold |
| GMBREW | 2024-05-24 | FMP_ONLY | — | SPLIT_OR_BONUS 5:4, factor 0.8 on 2024-05-24 | factor 0.8 is between 0.75 and 1.35: below the detector's threshold |
| KSHITIJPOL | 2024-06-18 | FMP_ONLY | — | SPLIT_OR_BONUS 1081:1000, factor 0.925069 on 2024-06-18 | factor 0.9251 is between 0.75 and 1.35: below the detector's threshold |
| SOBHA | 2024-06-19 | FMP_ONLY | — | SPLIT_OR_BONUS 1027:1000, factor 0.97371 on 2024-06-19 | factor 0.9737 is between 0.75 and 1.35: below the detector's threshold |
| SEPC | 2024-06-25 | FMP_ONLY | — | SPLIT_OR_BONUS 1037:1000, factor 0.96432 on 2024-06-25 | factor 0.9643 is between 0.75 and 1.35: below the detector's threshold |
| AVONMORE | 2024-06-28 | FMP_ONLY | — | SPLIT_OR_BONUS 10:1, factor 0.1 on 2024-06-28 | the detector could have seen this move; check the NSE closes on that date |
| GPTINFRA | 2024-07-03 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2024-07-03 | the detector could have seen this move; check the NSE closes on that date |
| VERTOZ | 2024-07-05 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2024-07-05 | the detector could have seen this move; check the NSE closes on that date |
| GATECH | 2024-07-16 | FMP_ONLY | — | SPLIT_OR_BONUS 1159:1000, factor 0.862813 on 2024-07-16 | factor 0.8628 is between 0.75 and 1.35: below the detector's threshold |
| AJMERA | 2024-08-02 | FMP_ONLY | — | SPLIT_OR_BONUS 51:50, factor 0.980392 on 2024-08-02 | factor 0.9804 is between 0.75 and 1.35: below the detector's threshold |
| AARTECH | 2024-08-09 | FMP_ONLY | — | SPLIT_OR_BONUS 3:2, factor 0.666667 on 2024-08-09 | the detector could have seen this move; check the NSE closes on that date |
| DJML | 2024-08-09 | FMP_ONLY | — | SPLIT_OR_BONUS 3:1, factor 0.333333 on 2024-08-09 | the detector could have seen this move; check the NSE closes on that date |
| GRPLTD | 2024-08-12 | FMP_ONLY | — | SPLIT_OR_BONUS 4:1, factor 0.25 on 2024-08-12 | the detector could have seen this move; check the NSE closes on that date |
| SGIL | 2024-09-11 | FMP_ONLY | — | SPLIT_OR_BONUS 128:125, factor 0.976562 on 2024-09-11 | factor 0.9766 is between 0.75 and 1.35: below the detector's threshold |
| NDL | 2024-09-19 | FMP_ONLY | — | SPLIT_OR_BONUS 10:1, factor 0.1 on 2024-09-19 | the detector could have seen this move; check the NSE closes on that date |
| SAKSOFT | 2024-09-19 | FMP_ONLY | — | SPLIT_OR_BONUS 5:4, factor 0.8 on 2024-09-19 | factor 0.8 is between 0.75 and 1.35: below the detector's threshold |
| AXITA | 2024-09-20 | FMP_ONLY | — | SPLIT_OR_BONUS 4:3, factor 0.75 on 2024-09-20 | factor 0.75 is not one of the detector's clean ratios |
| MINDTECK | 2024-09-20 | FMP_ONLY | — | SPLIT_OR_BONUS 5:4, factor 0.8 on 2024-09-20 | factor 0.8 is between 0.75 and 1.35: below the detector's threshold |
| UEL | 2024-09-20 | FMP_ONLY | — | SPLIT_OR_BONUS 5:4, factor 0.8 on 2024-09-20 | factor 0.8 is between 0.75 and 1.35: below the detector's threshold |
| HERCULES | 2024-10-11 | FMP_ONLY | — | SPLIT_OR_BONUS 289:125, factor 0.432526 on 2024-10-11 | factor 0.4325 is not one of the detector's clean ratios |
| VAISHALI | 2024-10-15 | FMP_ONLY | — | SPLIT_OR_BONUS 5:1, factor 0.2 on 2024-10-15 | the detector could have seen this move; check the NSE closes on that date |
| SUMEETINDS | 2024-10-18 | FMP_ONLY | — | CONSOLIDATION 1:20, factor 20 on 2024-10-18 | the detector could have seen this move; check the NSE closes on that date |
| PREMIERPOL | 2024-11-05 | FMP_ONLY | — | SPLIT_OR_BONUS 5:1, factor 0.2 on 2024-11-05 | the detector could have seen this move; check the NSE closes on that date |
| MOTISONS | 2024-11-08 | FMP_ONLY | — | SPLIT_OR_BONUS 10:1, factor 0.1 on 2024-11-08 | the detector could have seen this move; check the NSE closes on that date |
| WEL | 2024-11-12 | LEDGER_ONLY | SPLIT_OR_BONUS price ratio 0.1 (HIGH) | — | no FMP share-count row for this instrument within 5 days |
| RPEL | 2024-11-29 | LEDGER_ONLY | SPLIT_OR_BONUS price ratio 0.5 (HIGH) | — | no FMP share-count row for this instrument within 5 days |
| DIACABS | 2024-12-03 | FMP_ONLY | — | SPLIT_OR_BONUS 10:1, factor 0.1 on 2024-12-03 | the detector could have seen this move; check the NSE closes on that date |
| SHRADHA | 2024-12-10 | FMP_ONLY | — | SPLIT_OR_BONUS 5:2, factor 0.4 on 2024-12-10 | factor 0.4 is not one of the detector's clean ratios |
| PCJEWELLER | 2024-12-16 | FMP_ONLY | — | SPLIT_OR_BONUS 10:1, factor 0.1 on 2024-12-16 | the detector could have seen this move; check the NSE closes on that date |
| SKYGOLD | 2024-12-16 | FMP_ONLY | — | SPLIT_OR_BONUS 10:1, factor 0.1 on 2024-12-16 | the detector could have seen this move; check the NSE closes on that date |
| MOKSH | 2024-12-20 | FMP_ONLY | — | SPLIT_OR_BONUS 1139:1000, factor 0.877963 on 2024-12-20 | factor 0.878 is between 0.75 and 1.35: below the detector's threshold |
| KAMDHENU | 2025-01-08 | LEDGER_ONLY | SPLIT_OR_BONUS price ratio 0.1 (HIGH) | — | no FMP share-count row for this instrument within 5 days |
| SHRIRAMFIN | 2025-01-10 | LEDGER_ONLY | SPLIT_OR_BONUS price ratio 0.2 (HIGH) | — | no FMP share-count row for this instrument within 5 days |
| KITEX | 2025-01-17 | FMP_ONLY | — | SPLIT_OR_BONUS 3:1, factor 0.333333 on 2025-01-17 | the detector could have seen this move; check the NSE closes on that date |
| MAZDA | 2025-01-28 | FMP_ONLY | — | SPLIT_OR_BONUS 5:1, factor 0.2 on 2025-01-28 | the detector could have seen this move; check the NSE closes on that date |
| BURNPUR | 2025-01-30 | FMP_ONLY | — | CONSOLIDATION 1:5, factor 5 on 2025-01-30 | the detector could have seen this move; check the NSE closes on that date |
| SENCO | 2025-01-31 | LEDGER_ONLY | SPLIT_OR_BONUS price ratio 0.5 (HIGH) | — | no FMP share-count row for this instrument within 5 days |
| AGIIL | 2025-02-07 | LEDGER_ONLY | SPLIT_OR_BONUS price ratio 0.5 (HIGH) | — | no FMP share-count row for this instrument within 5 days |
| EFCIL | 2025-02-11 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2025-02-11 | the detector could have seen this move; check the NSE closes on that date |
| TTL | 2025-02-12 | FMP_ONLY | — | SPLIT_OR_BONUS 10:1, factor 0.1 on 2025-02-12 | the detector could have seen this move; check the NSE closes on that date |
| KOTHARIPRO | 2025-02-18 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2025-02-18 | the detector could have seen this move; check the NSE closes on that date |
| JINDWORLD | 2025-02-28 | RATIO_MISMATCH | SPLIT_OR_BONUS price ratio 0.25 (HIGH) | SPLIT_OR_BONUS 5:1, factor 0.2 on 2025-02-28 | same ex-date, factors differ by more than 2.5% |
| ACUTAAS | 2025-04-25 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2025-04-25 | the detector could have seen this move; check the NSE closes on that date |
| BASML | 2025-04-30 | FMP_ONLY | — | SPLIT_OR_BONUS 261:250, factor 0.957854 on 2025-04-30 | factor 0.9579 is between 0.75 and 1.35: below the detector's threshold |
| ABFRL | 2025-05-22 | LEDGER_ONLY | SPLIT_OR_BONUS price ratio 0.333333 (HIGH) | — | no FMP share-count row for this instrument within 5 days |
| BSE | 2025-05-23 | LEDGER_ONLY | SPLIT_OR_BONUS price ratio 0.333333 (HIGH) | — | no FMP share-count row for this instrument within 5 days |
| VIMTALABS | 2025-06-13 | LEDGER_ONLY | SPLIT_OR_BONUS price ratio 0.5 (HIGH) | — | no FMP share-count row for this instrument within 5 days |
| BAJFINANCE | 2025-06-16 | RATIO_MISMATCH | SPLIT_OR_BONUS price ratio 0.2 (MEDIUM) | SPLIT_OR_BONUS 2:1, factor 0.5 on 2025-06-16 | same ex-date, factors differ by more than 2.5% |
| VMART | 2025-06-23 | LEDGER_ONLY | SPLIT_OR_BONUS price ratio 0.25 (HIGH) | — | no FMP share-count row for this instrument within 5 days |
| VERTOZ | 2025-06-25 | FMP_ONLY | — | CONSOLIDATION 1:10, factor 10 on 2025-06-25 | the detector could have seen this move; check the NSE closes on that date |
| CCAVENUE | 2025-06-26 | FMP_ONLY | — | SPLIT_OR_BONUS 559:500, factor 0.894454 on 2025-06-26 | factor 0.8945 is between 0.75 and 1.35: below the detector's threshold |
| CONCOR | 2025-07-04 | FMP_ONLY | — | SPLIT_OR_BONUS 5:4, factor 0.8 on 2025-07-04 | factor 0.8 is between 0.75 and 1.35: below the detector's threshold |
| IRISDOREME | 2025-07-04 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2025-07-04 | the detector could have seen this move; check the NSE closes on that date |
| TTL | 2025-07-04 | FMP_ONLY | — | SPLIT_OR_BONUS 513:500, factor 0.974659 on 2025-07-04 | factor 0.9747 is between 0.75 and 1.35: below the detector's threshold |
| ANUHPHR | 2025-07-15 | LEDGER_ONLY | SPLIT_OR_BONUS price ratio 0.5 (HIGH) | — | no FMP share-count row for this instrument within 5 days |
| KILITCH | 2025-07-15 | FMP_ONLY | — | SPLIT_OR_BONUS 1021:1000, factor 0.979432 on 2025-07-15 | factor 0.9794 is between 0.75 and 1.35: below the detector's threshold |
| INDOTHAI | 2025-07-18 | FMP_ONLY | — | SPLIT_OR_BONUS 10:1, factor 0.1 on 2025-07-18 | the detector could have seen this move; check the NSE closes on that date |
| JTEKTINDIA | 2025-07-25 | FMP_ONLY | — | SPLIT_OR_BONUS 511:500, factor 0.978474 on 2025-07-25 | factor 0.9785 is between 0.75 and 1.35: below the detector's threshold |
| INOXWIND | 2025-07-29 | FMP_ONLY | — | SPLIT_OR_BONUS 507:500, factor 0.986193 on 2025-07-29 | factor 0.9862 is between 0.75 and 1.35: below the detector's threshold |
| KARURVYSYA | 2025-08-26 | FMP_ONLY | — | SPLIT_OR_BONUS 6:5, factor 0.833333 on 2025-08-26 | factor 0.8333 is between 0.75 and 1.35: below the detector's threshold |
| FISCHER | 2025-09-12 | LEDGER_ONLY | SPLIT_OR_BONUS price ratio 0.1 (HIGH) | — | no FMP share-count row for this instrument within 5 days |
| SUMEETINDS | 2025-10-03 | FMP_ONLY | — | SPLIT_OR_BONUS 5:1, factor 0.2 on 2025-10-03 | the detector could have seen this move; check the NSE closes on that date |
| UNIVASTU | 2025-10-13 | LEDGER_ONLY | SPLIT_OR_BONUS price ratio 0.333333 (HIGH) | — | no FMP share-count row for this instrument within 5 days |
| GOKULAGRO | 2025-10-14 | LEDGER_ONLY | SPLIT_OR_BONUS price ratio 0.5 (HIGH) | — | no FMP share-count row for this instrument within 5 days |
| ABINFRA | 2025-10-17 | LEDGER_ONLY | SPLIT_OR_BONUS price ratio 0.1 (HIGH) | — | no FMP share-count row for this instrument within 5 days |
| ROLEXRINGS | 2025-10-17 | LEDGER_ONLY | SPLIT_OR_BONUS price ratio 0.1 (HIGH) | — | no FMP share-count row for this instrument within 5 days |
| VIVIANA | 2025-11-19 | FMP_ONLY | — | SPLIT_OR_BONUS 8:5, factor 0.625 on 2025-11-19 | factor 0.625 is not one of the detector's clean ratios |
| HDFCAMC | 2025-11-26 | LEDGER_ONLY | SPLIT_OR_BONUS price ratio 0.5 (MEDIUM) | — | no FMP share-count row for this instrument within 5 days |
| SIKKO | 2025-11-27 | FMP_ONLY | — | SPLIT_OR_BONUS 10:1, factor 0.1 on 2025-11-27 | the detector could have seen this move; check the NSE closes on that date |
| SIKKO | 2025-12-08 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2025-12-08 | the detector could have seen this move; check the NSE closes on that date |
| BHARATRAS | 2025-12-12 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2025-12-12 | the detector could have seen this move; check the NSE closes on that date |
| MONEYBOXX | 2025-12-15 | LEDGER_ONLY | SPLIT_OR_BONUS price ratio 0.5 (HIGH) | — | no FMP share-count row for this instrument within 5 days |
| ORIENTTECH | 2026-01-05 | FMP_ONLY | — | SPLIT_OR_BONUS 11:10, factor 0.909091 on 2026-01-05 | factor 0.9091 is between 0.75 and 1.35: below the detector's threshold |
| AJMERA | 2026-01-14 | DATE_MISMATCH | SPLIT_OR_BONUS price ratio 0.2 (HIGH) | SPLIT_OR_BONUS 5:1, factor 0.2 on 2026-01-15 | FMP's date is +1 calendar day(s) from the ledger's |
| AXITA | 2026-02-13 | FMP_ONLY | — | SPLIT_OR_BONUS 11:10, factor 0.909091 on 2026-02-13 | factor 0.9091 is between 0.75 and 1.35: below the detector's threshold |
| DELPHIFX | 2026-02-13 | FMP_ONLY | — | SPLIT_OR_BONUS 3:1, factor 0.333333 on 2026-02-13 | the detector could have seen this move; check the NSE closes on that date |
| INFOBEAN | 2026-02-27 | LEDGER_ONLY | SPLIT_OR_BONUS price ratio 0.25 (HIGH) | — | no FMP share-count row for this instrument within 5 days |
| SILVERTUC | 2026-03-06 | RATIO_MISMATCH | SPLIT_OR_BONUS price ratio 0.2 (MEDIUM) | SPLIT_OR_BONUS 2:1, factor 0.5 on 2026-03-06 | same ex-date, factors differ by more than 2.5% |
| RNBDENIMS | 2026-04-02 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2026-04-02 | the detector could have seen this move; check the NSE closes on that date |
| GRAUWEIL | 2026-04-20 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2026-04-20 | the detector could have seen this move; check the NSE closes on that date |
| CUB | 2026-06-12 | FMP_ONLY | — | SPLIT_OR_BONUS 4:3, factor 0.75 on 2026-06-12 | factor 0.75 is not one of the detector's clean ratios |
| BRIGADE | 2026-06-17 | FMP_ONLY | — | SPLIT_OR_BONUS 4:3, factor 0.75 on 2026-06-17 | factor 0.75 is not one of the detector's clean ratios |
| KOTYARK | 2026-06-24 | FMP_ONLY | — | SPLIT_OR_BONUS 11:1, factor 0.0909091 on 2026-06-24 | factor 0.09091 is not one of the detector's clean ratios |
| GOLDIAM | 2026-07-10 | FMP_ONLY | — | SPLIT_OR_BONUS 4:3, factor 0.75 on 2026-07-10 | factor 0.75 is not one of the detector's clean ratios |
| SABEVENTS | 2026-08-05 | FMP_ONLY | — | CONSOLIDATION 1:20, factor 20 on 2026-08-05 | the detector could have seen this move; check the NSE closes on that date |
| GENESYS | 2026-08-06 | LEDGER_ONLY | SPLIT_OR_BONUS price ratio 0.666667 (HIGH) | — | no FMP share-count row for this instrument within 5 days |
| KSE | 2026-08-17 | FMP_ONLY | — | SPLIT_OR_BONUS 10:1, factor 0.1 on 2026-08-17 | the detector could have seen this move; check the NSE closes on that date |

## Reviewer notes

Written after the results were seen. They explain disagreements; they do not change the gate or the verdict.

This run reads **`governance/corporate_actions/nse-ca-v2.json`** (detector `ca_detect/2`), as the
Inputs section says. The title and the gate's scope paragraph are the script's fixed text, written
for v1; the gate's rule and its 90% threshold are applied unchanged. The script was not edited
(`--ledger` already existed).

**The PASS is not independent evidence.** v2 uses these same FMP rows as corroboration: a
same-day FMP match can raise an entry to HIGH (19 entries), FMP's exact terms can be the ratio
when the NSE price matches them within 2.5% (22), and FMP rows decide how a same-day split +
bonus is split into components (6). Those 44 HIGH entries match by construction. Two measures
that do not lean on FMP, from the same inputs:

| Ledger | HIGH matched | Rate | Gate |
|---|---|---|---|
| `nse-ca-v1` (same FMP build and master build `eb4f63ce5c8022df`) | 130 / 148 | 87.8% | FAIL |
| v2 detector with FMP switched off (`--no-fmp`, sensitivity only) | 246 / 275 | 89.5% | FAIL |
| `nse-ca-v2`, HIGH entries whose HIGH does not depend on FMP | 246 / 269 | 91.4% | (reported only) |
| `nse-ca-v2` as written (this report) | 290 / 313 | 92.7% | PASS |

Each component of a decomposed day is compared on its own. For 360ONE and LINC (0.5 + 0.5), the
MEDIUM residual matches the same FMP row as the corroborated component. This affects only the
MEDIUM rate, which is not gated.

Analysis and spot-checks: `docs/fmp/evidence/E12-S3-ledger-v2.md`.
