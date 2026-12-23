# E12-S3 — FMP Indian splits against the detector ledger `nse-ca-v1`

Generated 2026-12-22T19:00:49Z by `scripts/backtest/reconcile_corporate_actions.py` (no network).

**Verdict: FAIL** — HIGH-confidence match rate 87.8% (130 of 148), threshold 90%.

This is a report. It changes neither the ledger nor the FMP rows and approves nothing.

## Inputs

- Ledger: `governance/corporate_actions/nse-ca-v1.json` version `v1`, digest `f2cef1499d9b5e84dc84db5dac8ee01712bdc20b3883801282e9293f5cc835c9`, 249 events.
- FMP: `/private/tmp/claude-501/s/729070871092/scratchpad/agent-actions/preview_splits_in` (market=NSE/part-0.parquet); ingest `quarantine/fmp/dataset=splits_in/ingest_date=2026-12-22`; curator version `1+instruments=b282c18839900634`.
- Instrument master build `b282c18839900634`.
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
| Ledger events / in window | 249 / 249 |
| Compared (HIGH / MEDIUM) | 158 (148 / 10) |
| Matched HIGH | 130 of 148 (87.8%) |
| Matched MEDIUM (not gated) | 8 of 10 (80.0%) |
| FMP rows / share-count rows / share-count rows in window | 1798 / 1796 / 711 |
| FMP-only rows (of which the detector could have seen) | 566 (360) |
| DATE_MISMATCH | 1 |
| FMP_ONLY | 566 |
| LEDGER_ONLY | 13 |
| MATCH | 138 |
| RATIO_MISMATCH | 6 |

### Ledger events not compared

- the instrument has no FMP symbol: 91 — UVSL 2019-10-07, UVSL 2019-10-09, UVSL 2019-10-10, UVSL 2019-10-14, UVSL 2019-10-30, UVSL 2019-11-06, UVSL 2019-12-18, UVSL 2019-12-20, UVSL 2019-12-30, UVSL 2020-01-09, UVSL 2020-01-10, UVSL 2020-01-13, UVSL 2020-01-14, UVSL 2020-01-15, UVSL 2020-01-17, UVSL 2020-02-03, UVSL 2020-02-04, UVSL 2020-02-10, UVSL 2020-02-14, UVSL 2020-02-20, UVSL 2020-02-24, UVSL 2020-02-26, UVSL 2020-02-27, UVSL 2020-03-02, UVSL 2020-03-03, KSERASERA 2020-03-09, KSERASERA 2020-03-17, IBULHSGFIN 2020-03-19, KSERASERA 2020-03-24, KSERASERA 2020-03-26, KSERASERA 2020-03-27, KSERASERA 2020-04-09, KSERASERA 2020-04-13, KSERASERA 2020-04-15, KSERASERA 2020-04-17, KSERASERA 2020-04-21, KSERASERA 2020-04-23, KSERASERA 2020-04-24, KSERASERA 2020-04-27, KSERASERA 2020-04-29, KSERASERA 2020-05-05, KSERASERA 2020-05-06, VISHAL 2020-12-16, HDFCNIFETF 2021-02-17, HDFCSENETF 2021-02-17, KOTAKGOLD 2021-07-22, ICICI500 2021-10-28, BSLSENETFG 2021-11-25, VISHAL 2022-03-10, COSMOFILMS 2022-06-16, MINDAIND 2022-07-07, SONAMCLOCK 2022-07-14, MOLOWVOL 2022-08-11, MOMOMENTUM 2022-08-11, ICICIMOM30 2022-08-12, ICICIBANKN 2022-09-01, ICICITECH 2022-09-01, TDPOWERSYS 2022-10-31, UTINIFTETF 2023-09-25, HDFCLOWVOL 2023-10-20, HDFCMID150 2023-10-20, HDFCMOMENT 2023-10-20, HDFCNEXT50 2023-10-20, HDFCNIF100 2023-10-20, KRISHANA 2023-10-25, HDFCNIFBAN 2024-02-02, HDFCNIFIT 2024-02-02, HDFCPVTBAN 2024-02-02, HDFCSENSEX 2024-02-02, LOWVOLIETF 2024-03-01, NV20IETF 2024-03-01, PVTBANIETF 2024-03-01, ALPL30IETF 2024-05-10, MIDCAPIETF 2024-05-10, MIDSELIETF 2024-05-10, NIF100IETF 2024-05-10, QUAL30IETF 2024-05-10, GROWWGOLD 2026-02-06, QNIFTY 2026-02-13, BANKNIFTY1 2026-02-27, CONS 2026-02-27, MIDCAP 2026-02-27, NV20 2026-02-27, MIDQ50ADD 2026-07-03, MWL 2026-07-10, IVZINNIFTY 2026-07-31, KIRLPNU 2026-08-18, TDPOWERSYS 2026-08-24, CORDELIA 2026-08-25, GOLDADD 2026-08-28, SILVERADD 2026-08-28

## Disagreements (586)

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
| TRIDENT | 2019-12-13 | FMP_ONLY | — | SPLIT_OR_BONUS 10:1, factor 0.1 on 2019-12-13 | the detector could have seen this move; check the NSE closes on that date |
| GOLDBEES | 2019-12-19 | FMP_ONLY | — | SPLIT_OR_BONUS 100:1, factor 0.01 on 2019-12-19 | factor 0.01 is not one of the detector's clean ratios |
| HNGSNGBEES | 2019-12-19 | FMP_ONLY | — | SPLIT_OR_BONUS 10:1, factor 0.1 on 2019-12-19 | the detector could have seen this move; check the NSE closes on that date |
| UNIVASTU | 2019-12-19 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2019-12-19 | the detector could have seen this move; check the NSE closes on that date |
| MMP | 2019-12-30 | FMP_ONLY | — | SPLIT_OR_BONUS 3:2, factor 0.666667 on 2019-12-30 | the detector could have seen this move; check the NSE closes on that date |
| PIRAMALFIN | 2019-12-30 | FMP_ONLY | — | SPLIT_OR_BONUS 128:125, factor 0.976562 on 2019-12-30 | factor 0.9766 is between 0.75 and 1.35: below the detector's threshold |
| VERTOZ | 2020-01-02 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2020-01-02 | the detector could have seen this move; check the NSE closes on that date |
| BAJAJELEC | 2020-02-05 | FMP_ONLY | — | SPLIT_OR_BONUS 41:40, factor 0.97561 on 2020-02-05 | factor 0.9756 is between 0.75 and 1.35: below the detector's threshold |
| VINATIORGA | 2020-02-05 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2020-02-05 | the detector could have seen this move; check the NSE closes on that date |
| BROOKS | 2020-02-11 | FMP_ONLY | — | SPLIT_OR_BONUS 1199:1000, factor 0.834028 on 2020-02-11 | factor 0.834 is between 0.75 and 1.35: below the detector's threshold |
| SILLYMONKS | 2020-02-11 | FMP_ONLY | — | SPLIT_OR_BONUS 11:5, factor 0.454545 on 2020-02-11 | factor 0.4545 is not one of the detector's clean ratios |
| ARROWGREEN | 2020-02-12 | FMP_ONLY | — | SPLIT_OR_BONUS 1073:1000, factor 0.931966 on 2020-02-12 | factor 0.932 is between 0.75 and 1.35: below the detector's threshold |
| RADIOCITY | 2020-03-12 | FMP_ONLY | — | SPLIT_OR_BONUS 5:4, factor 0.8 on 2020-03-12 | factor 0.8 is between 0.75 and 1.35: below the detector's threshold |
| ARVINDFASN | 2020-03-17 | FMP_ONLY | — | SPLIT_OR_BONUS 1313:1000, factor 0.761615 on 2020-03-17 | factor 0.7616 is between 0.75 and 1.35: below the detector's threshold |
| KTKBANK | 2020-03-17 | FMP_ONLY | — | SPLIT_OR_BONUS 11:10, factor 0.909091 on 2020-03-17 | factor 0.9091 is between 0.75 and 1.35: below the detector's threshold |
| AAKASH | 2020-03-26 | FMP_ONLY | — | SPLIT_OR_BONUS 3:2, factor 0.666667 on 2020-03-26 | the detector could have seen this move; check the NSE closes on that date |
| IRCON | 2020-04-03 | FMP_ONLY | — | SPLIT_OR_BONUS 5:1, factor 0.2 on 2020-04-03 | the detector could have seen this move; check the NSE closes on that date |
| REFEX | 2020-06-16 | FMP_ONLY | — | SPLIT_OR_BONUS 129:125, factor 0.968992 on 2020-06-16 | factor 0.969 is between 0.75 and 1.35: below the detector's threshold |
| MOTOGENFIN | 2020-06-19 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2020-06-19 | the detector could have seen this move; check the NSE closes on that date |
| ABFRL | 2020-06-30 | FMP_ONLY | — | SPLIT_OR_BONUS 507:500, factor 0.986193 on 2020-06-30 | factor 0.9862 is between 0.75 and 1.35: below the detector's threshold |
| MACPOWER | 2020-06-30 | FMP_ONLY | — | SPLIT_OR_BONUS 51:50, factor 0.980392 on 2020-06-30 | factor 0.9804 is between 0.75 and 1.35: below the detector's threshold |
| GTECJAINX | 2020-07-01 | FMP_ONLY | — | SPLIT_OR_BONUS 31:10, factor 0.322581 on 2020-07-01 | factor 0.3226 is not one of the detector's clean ratios |
| PVRINOX | 2020-07-09 | FMP_ONLY | — | SPLIT_OR_BONUS 509:500, factor 0.982318 on 2020-07-09 | factor 0.9823 is between 0.75 and 1.35: below the detector's threshold |
| SHRIRAMFIN | 2020-07-09 | FMP_ONLY | — | SPLIT_OR_BONUS 513:500, factor 0.974659 on 2020-07-09 | factor 0.9747 is between 0.75 and 1.35: below the detector's threshold |
| KUANTUM | 2020-07-14 | FMP_ONLY | — | SPLIT_OR_BONUS 10:1, factor 0.1 on 2020-07-14 | the detector could have seen this move; check the NSE closes on that date |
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
| AARTIDRUGS | 2020-09-30 | FMP_ONLY | — | SPLIT_OR_BONUS 4:1, factor 0.25 on 2020-09-30 | the detector could have seen this move; check the NSE closes on that date |
| GAEL | 2020-10-01 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2020-10-01 | the detector could have seen this move; check the NSE closes on that date |
| SAGARDEEP | 2020-10-05 | FMP_ONLY | — | SPLIT_OR_BONUS 3:2, factor 0.666667 on 2020-10-05 | the detector could have seen this move; check the NSE closes on that date |
| SHRENIK | 2020-10-08 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2020-10-08 | the detector could have seen this move; check the NSE closes on that date |
| ZODIAC | 2020-10-08 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2020-10-08 | the detector could have seen this move; check the NSE closes on that date |
| ARVEE | 2020-10-13 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2020-10-13 | the detector could have seen this move; check the NSE closes on that date |
| MAHESHWARI | 2020-10-13 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2020-10-13 | the detector could have seen this move; check the NSE closes on that date |
| IRISDOREME | 2020-10-14 | FMP_ONLY | — | SPLIT_OR_BONUS 7:2, factor 0.285714 on 2020-10-14 | factor 0.2857 is not one of the detector's clean ratios |
| SDBL | 2020-10-15 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2020-10-15 | the detector could have seen this move; check the NSE closes on that date |
| ASIANTILES | 2020-11-09 | FMP_ONLY | — | SPLIT_OR_BONUS 5:1, factor 0.2 on 2020-11-09 | the detector could have seen this move; check the NSE closes on that date |
| GLOBAL | 2020-11-12 | FMP_ONLY | — | SPLIT_OR_BONUS 41:10, factor 0.243902 on 2020-11-12 | the detector could have seen this move; check the NSE closes on that date |
| DIGJAMLMTD | 2020-11-19 | FMP_ONLY | — | CONSOLIDATION 333:10000, factor 30.03 on 2020-11-19 | factor 30.03 is not one of the detector's clean ratios |
| SHOPERSTOP | 2020-11-19 | FMP_ONLY | — | SPLIT_OR_BONUS 132:125, factor 0.94697 on 2020-11-19 | factor 0.947 is between 0.75 and 1.35: below the detector's threshold |
| PRICOLLTD | 2020-11-24 | FMP_ONLY | — | SPLIT_OR_BONUS 9:8, factor 0.888889 on 2020-11-24 | factor 0.8889 is between 0.75 and 1.35: below the detector's threshold |
| AKG | 2020-12-07 | FMP_ONLY | — | SPLIT_OR_BONUS 8:5, factor 0.625 on 2020-12-07 | factor 0.625 is not one of the detector's clean ratios |
| HATSUN | 2020-12-09 | FMP_ONLY | — | SPLIT_OR_BONUS 4:3, factor 0.75 on 2020-12-09 | factor 0.75 is not one of the detector's clean ratios |
| VALIANTORG | 2020-12-24 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2020-12-24 | the detector could have seen this move; check the NSE closes on that date |
| PILANIINVS | 2020-12-31 | FMP_ONLY | — | SPLIT_OR_BONUS 7:5, factor 0.714286 on 2020-12-31 | factor 0.7143 is not one of the detector's clean ratios |
| SILGO | 2021-01-07 | FMP_ONLY | — | SPLIT_OR_BONUS 5:4, factor 0.8 on 2021-01-07 | factor 0.8 is between 0.75 and 1.35: below the detector's threshold |
| GANGAFORGE | 2021-01-11 | FMP_ONLY | — | SPLIT_OR_BONUS 4:3, factor 0.75 on 2021-01-11 | factor 0.75 is not one of the detector's clean ratios |
| ORTINGLOBE | 2021-01-12 | FMP_ONLY | — | CONSOLIDATION 12:25, factor 2.08333 on 2021-01-12 | factor 2.083 is not one of the detector's clean ratios |
| URJA | 2021-01-14 | FMP_ONLY | — | SPLIT_OR_BONUS 261:250, factor 0.957854 on 2021-01-14 | factor 0.9579 is between 0.75 and 1.35: below the detector's threshold |
| LTF | 2021-01-21 | FMP_ONLY | — | SPLIT_OR_BONUS 43:40, factor 0.930233 on 2021-01-21 | factor 0.9302 is between 0.75 and 1.35: below the detector's threshold |
| EQUIPPP | 2021-02-08 | FMP_ONLY | — | CONSOLIDATION 1:20, factor 20 on 2021-02-08 | the detector could have seen this move; check the NSE closes on that date |
| PATINTLOG | 2021-02-17 | FMP_ONLY | — | SPLIT_OR_BONUS 133:100, factor 0.75188 on 2021-02-17 | factor 0.7519 is between 0.75 and 1.35: below the detector's threshold |
| UNITEDPOLY | 2021-02-17 | FMP_ONLY | — | SPLIT_OR_BONUS 3:1, factor 0.333333 on 2021-02-17 | the detector could have seen this move; check the NSE closes on that date |
| MARINE | 2021-02-18 | FMP_ONLY | — | SPLIT_OR_BONUS 5:1, factor 0.2 on 2021-02-18 | the detector could have seen this move; check the NSE closes on that date |
| ARVINDFASN | 2021-02-23 | FMP_ONLY | — | SPLIT_OR_BONUS 128:125, factor 0.976562 on 2021-02-23 | factor 0.9766 is between 0.75 and 1.35: below the detector's threshold |
| DIGJAMLMTD | 2021-03-03 | FMP_ONLY | — | CONSOLIDATION 33333:1e+06, factor 30.0003 on 2021-03-03 | factor 30 is not one of the detector's clean ratios |
| SELMC | 2021-03-09 | FMP_ONLY | — | CONSOLIDATION 1:1000, factor 1000 on 2021-03-09 | factor 1000 is not one of the detector's clean ratios |
| AJOONI | 2021-03-10 | FMP_ONLY | — | SPLIT_OR_BONUS 10:9, factor 0.9 on 2021-03-10 | factor 0.9 is between 0.75 and 1.35: below the detector's threshold |
| ASTRAL | 2021-03-18 | FMP_ONLY | — | SPLIT_OR_BONUS 4:3, factor 0.75 on 2021-03-18 | factor 0.75 is not one of the detector's clean ratios |
| CCAVENUE | 2021-03-18 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2021-03-18 | the detector could have seen this move; check the NSE closes on that date |
| DIXON | 2021-03-18 | FMP_ONLY | — | SPLIT_OR_BONUS 5:1, factor 0.2 on 2021-03-18 | the detector could have seen this move; check the NSE closes on that date |
| SIKKO | 2021-03-18 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2021-03-18 | the detector could have seen this move; check the NSE closes on that date |
| KDDL | 2021-03-30 | FMP_ONLY | — | SPLIT_OR_BONUS 1013:1000, factor 0.987167 on 2021-03-30 | factor 0.9872 is between 0.75 and 1.35: below the detector's threshold |
| WEWIN | 2021-03-30 | FMP_ONLY | — | SPLIT_OR_BONUS 3:1, factor 0.333333 on 2021-03-30 | the detector could have seen this move; check the NSE closes on that date |
| LIBAS | 2021-04-06 | FMP_ONLY | — | SPLIT_OR_BONUS 6:5, factor 0.833333 on 2021-04-06 | factor 0.8333 is between 0.75 and 1.35: below the detector's threshold |
| FINPIPE | 2021-04-15 | FMP_ONLY | — | SPLIT_OR_BONUS 5:1, factor 0.2 on 2021-04-15 | the detector could have seen this move; check the NSE closes on that date |
| TSFINV | 2021-04-26 | FMP_ONLY | — | SPLIT_OR_BONUS 9:8, factor 0.888889 on 2021-04-26 | factor 0.8889 is between 0.75 and 1.35: below the detector's threshold |
| PAR | 2021-04-27 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2021-04-27 | the detector could have seen this move; check the NSE closes on that date |
| VAIBHAVGBL | 2021-05-07 | FMP_ONLY | — | SPLIT_OR_BONUS 5:1, factor 0.2 on 2021-05-07 | the detector could have seen this move; check the NSE closes on that date |
| ALKYLAMINE | 2021-05-11 | FMP_ONLY | — | SPLIT_OR_BONUS 5:2, factor 0.4 on 2021-05-11 | factor 0.4 is not one of the detector's clean ratios |
| IRCON | 2021-05-20 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2021-05-20 | the detector could have seen this move; check the NSE closes on that date |
| VIKASLIFE | 2021-05-20 | FMP_ONLY | — | SPLIT_OR_BONUS 23:20, factor 0.869565 on 2021-05-20 | factor 0.8696 is between 0.75 and 1.35: below the detector's threshold |
| KSOLVES | 2021-06-04 | FMP_ONLY | — | SPLIT_OR_BONUS 4:1, factor 0.25 on 2021-06-04 | the detector could have seen this move; check the NSE closes on that date |
| JAYBARMARU | 2021-06-07 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2021-06-07 | the detector could have seen this move; check the NSE closes on that date |
| VIKASECO | 2021-06-09 | FMP_ONLY | — | SPLIT_OR_BONUS 279:200, factor 0.716846 on 2021-06-09 | factor 0.7168 is not one of the detector's clean ratios |
| VBL | 2021-06-10 | FMP_ONLY | — | SPLIT_OR_BONUS 3:2, factor 0.666667 on 2021-06-10 | the detector could have seen this move; check the NSE closes on that date |
| INVENTURE | 2021-06-24 | FMP_ONLY | — | SPLIT_OR_BONUS 10:1, factor 0.1 on 2021-06-24 | the detector could have seen this move; check the NSE closes on that date |
| MICEL | 2021-06-24 | FMP_ONLY | — | CONSOLIDATION 1:4, factor 4 on 2021-06-24 | the detector could have seen this move; check the NSE closes on that date |
| SIGMAADV | 2021-07-12 | FMP_ONLY | — | SPLIT_OR_BONUS 593:500, factor 0.84317 on 2021-07-12 | factor 0.8432 is between 0.75 and 1.35: below the detector's threshold |
| SALASAR | 2021-07-13 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2021-07-13 | the detector could have seen this move; check the NSE closes on that date |
| VEEDOL | 2021-07-26 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2021-07-26 | the detector could have seen this move; check the NSE closes on that date |
| ABMINTLLTD | 2021-07-27 | FMP_ONLY | — | CONSOLIDATION 4:5, factor 1.25 on 2021-07-27 | factor 1.25 is between 0.75 and 1.35: below the detector's threshold |
| POWERGRID | 2021-07-29 | FMP_ONLY | — | SPLIT_OR_BONUS 4:3, factor 0.75 on 2021-07-29 | factor 0.75 is not one of the detector's clean ratios |
| MAANALU | 2021-08-02 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2021-08-02 | the detector could have seen this move; check the NSE closes on that date |
| GLOBE | 2021-08-03 | FMP_ONLY | — | SPLIT_OR_BONUS 3:1, factor 0.333333 on 2021-08-03 | the detector could have seen this move; check the NSE closes on that date |
| KSHITIJPOL | 2021-08-13 | FMP_ONLY | — | CONSOLIDATION 1.16667e+06:5e+06, factor 4.28571 on 2021-08-13 | factor 4.286 is not one of the detector's clean ratios |
| BCG | 2021-08-18 | FMP_ONLY | — | SPLIT_OR_BONUS 5:4, factor 0.8 on 2021-08-18 | factor 0.8 is between 0.75 and 1.35: below the detector's threshold |
| 3IINFOLTD | 2021-08-30 | FMP_ONLY | — | CONSOLIDATION 1:10, factor 10 on 2021-08-30 | the detector could have seen this move; check the NSE closes on that date |
| MITTAL | 2021-08-31 | FMP_ONLY | — | SPLIT_OR_BONUS 11:10, factor 0.909091 on 2021-08-31 | factor 0.9091 is between 0.75 and 1.35: below the detector's threshold |
| RAJMET | 2021-09-02 | FMP_ONLY | — | SPLIT_OR_BONUS 3:2, factor 0.666667 on 2021-09-02 | the detector could have seen this move; check the NSE closes on that date |
| KSOLVES | 2021-09-06 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2021-09-06 | the detector could have seen this move; check the NSE closes on that date |
| ASIANTILES | 2021-09-08 | FMP_ONLY | — | SPLIT_OR_BONUS 1183:1000, factor 0.845309 on 2021-09-08 | factor 0.8453 is between 0.75 and 1.35: below the detector's threshold |
| BASML | 2021-09-08 | RATIO_MISMATCH | SPLIT_OR_BONUS price ratio 0.666667 (HIGH) | SPLIT_OR_BONUS 31:20, factor 0.645161 on 2021-09-08 | same ex-date, factors differ by more than 2.5% |
| MHRIL | 2021-09-08 | FMP_ONLY | — | SPLIT_OR_BONUS 3:2, factor 0.666667 on 2021-09-08 | the detector could have seen this move; check the NSE closes on that date |
| VISHWARAJ | 2021-09-08 | FMP_ONLY | — | SPLIT_OR_BONUS 5:1, factor 0.2 on 2021-09-08 | the detector could have seen this move; check the NSE closes on that date |
| GANGAFORGE | 2021-09-13 | FMP_ONLY | — | SPLIT_OR_BONUS 10:1, factor 0.1 on 2021-09-13 | the detector could have seen this move; check the NSE closes on that date |
| KANPRPLA | 2021-09-15 | FMP_ONLY | — | SPLIT_OR_BONUS 3:2, factor 0.666667 on 2021-09-15 | the detector could have seen this move; check the NSE closes on that date |
| APLAPOLLO | 2021-09-16 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2021-09-16 | the detector could have seen this move; check the NSE closes on that date |
| KESORAMIND | 2021-09-16 | FMP_ONLY | — | SPLIT_OR_BONUS 146:125, factor 0.856164 on 2021-09-16 | factor 0.8562 is between 0.75 and 1.35: below the detector's threshold |
| TPLPLASTEH | 2021-09-16 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2021-09-16 | the detector could have seen this move; check the NSE closes on that date |
| CESC | 2021-09-17 | FMP_ONLY | — | SPLIT_OR_BONUS 10:1, factor 0.1 on 2021-09-17 | the detector could have seen this move; check the NSE closes on that date |
| RPPINFRA | 2021-09-17 | FMP_ONLY | — | SPLIT_OR_BONUS 53:40, factor 0.754717 on 2021-09-17 | factor 0.7547 is between 0.75 and 1.35: below the detector's threshold |
| LIBAS | 2021-09-21 | FMP_ONLY | — | SPLIT_OR_BONUS 6:5, factor 0.833333 on 2021-09-21 | factor 0.8333 is between 0.75 and 1.35: below the detector's threshold |
| ARTEMISMED | 2021-09-23 | FMP_ONLY | — | SPLIT_OR_BONUS 10:1, factor 0.1 on 2021-09-23 | the detector could have seen this move; check the NSE closes on that date |
| KPRMILL | 2021-09-24 | FMP_ONLY | — | SPLIT_OR_BONUS 5:1, factor 0.2 on 2021-09-24 | the detector could have seen this move; check the NSE closes on that date |
| BHARTIARTL | 2021-09-27 | FMP_ONLY | — | SPLIT_OR_BONUS 509:500, factor 0.982318 on 2021-09-27 | factor 0.9823 is between 0.75 and 1.35: below the detector's threshold |
| CLEDUCATE | 2021-09-30 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2021-09-30 | the detector could have seen this move; check the NSE closes on that date |
| ACEINTEG | 2021-10-07 | FMP_ONLY | — | SPLIT_OR_BONUS 3:2, factor 0.666667 on 2021-10-07 | the detector could have seen this move; check the NSE closes on that date |
| AFFLE | 2021-10-07 | FMP_ONLY | — | SPLIT_OR_BONUS 5:1, factor 0.2 on 2021-10-07 | the detector could have seen this move; check the NSE closes on that date |
| HECPROJECT | 2021-10-07 | FMP_ONLY | — | SPLIT_OR_BONUS 5:1, factor 0.2 on 2021-10-07 | the detector could have seen this move; check the NSE closes on that date |
| TIRUPATIFL | 2021-10-07 | FMP_ONLY | — | SPLIT_OR_BONUS 7:4, factor 0.571429 on 2021-10-07 | factor 0.5714 is not one of the detector's clean ratios |
| DCMSRIND | 2021-10-08 | FMP_ONLY | — | SPLIT_OR_BONUS 5:1, factor 0.2 on 2021-10-08 | the detector could have seen this move; check the NSE closes on that date |
| THEJO | 2021-10-12 | FMP_ONLY | — | SPLIT_OR_BONUS 3:1, factor 0.333333 on 2021-10-12 | the detector could have seen this move; check the NSE closes on that date |
| SRF | 2021-10-13 | FMP_ONLY | — | SPLIT_OR_BONUS 5:1, factor 0.2 on 2021-10-13 | the detector could have seen this move; check the NSE closes on that date |
| CROWN | 2021-10-18 | FMP_ONLY | — | SPLIT_OR_BONUS 5:1, factor 0.2 on 2021-10-18 | the detector could have seen this move; check the NSE closes on that date |
| PRITI | 2021-10-20 | FMP_ONLY | — | SPLIT_OR_BONUS 4:1, factor 0.25 on 2021-10-20 | the detector could have seen this move; check the NSE closes on that date |
| DEVIT | 2021-10-21 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2021-10-21 | the detector could have seen this move; check the NSE closes on that date |
| TEXRAIL | 2021-10-21 | FMP_ONLY | — | SPLIT_OR_BONUS 1101:1000, factor 0.908265 on 2021-10-21 | factor 0.9083 is between 0.75 and 1.35: below the detector's threshold |
| VISHWARAJ | 2021-10-21 | FMP_ONLY | — | SPLIT_OR_BONUS 5:1, factor 0.2 on 2021-10-21 | the detector could have seen this move; check the NSE closes on that date |
| RAJRILTD | 2021-10-25 | FMP_ONLY | — | CONSOLIDATION 1:100, factor 100 on 2021-10-25 | factor 100 is not one of the detector's clean ratios |
| GPIL | 2021-10-26 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2021-10-26 | the detector could have seen this move; check the NSE closes on that date |
| BHARATGEAR | 2021-10-28 | FMP_ONLY | — | SPLIT_OR_BONUS 1037:1000, factor 0.96432 on 2021-10-28 | factor 0.9643 is between 0.75 and 1.35: below the detector's threshold |
| IRCTC | 2021-10-28 | FMP_ONLY | — | SPLIT_OR_BONUS 5:1, factor 0.2 on 2021-10-28 | the detector could have seen this move; check the NSE closes on that date |
| PATINTLOG | 2021-10-28 | FMP_ONLY | — | SPLIT_OR_BONUS 163:100, factor 0.613497 on 2021-10-28 | factor 0.6135 is not one of the detector's clean ratios |
| VIKASLIFE | 2021-10-29 | FMP_ONLY | — | SPLIT_OR_BONUS 521:500, factor 0.959693 on 2021-10-29 | factor 0.9597 is between 0.75 and 1.35: below the detector's threshold |
| INDHOTEL | 2021-11-11 | FMP_ONLY | — | SPLIT_OR_BONUS 1031:1000, factor 0.969932 on 2021-11-11 | factor 0.9699 is between 0.75 and 1.35: below the detector's threshold |
| BIGBLOC | 2021-11-15 | FMP_ONLY | — | SPLIT_OR_BONUS 5:1, factor 0.2 on 2021-11-15 | the detector could have seen this move; check the NSE closes on that date |
| MANINFRA | 2021-11-17 | FMP_ONLY | — | SPLIT_OR_BONUS 3:2, factor 0.666667 on 2021-11-17 | the detector could have seen this move; check the NSE closes on that date |
| SSWL | 2021-11-18 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2021-11-18 | the detector could have seen this move; check the NSE closes on that date |
| VIKASECO | 2021-11-24 | FMP_ONLY | — | SPLIT_OR_BONUS 231:200, factor 0.865801 on 2021-11-24 | factor 0.8658 is between 0.75 and 1.35: below the detector's threshold |
| BSLGOLDETF | 2021-11-25 | FMP_ONLY | — | SPLIT_OR_BONUS 100:1, factor 0.01 on 2021-11-25 | factor 0.01 is not one of the detector's clean ratios |
| APOLLOPIPE | 2021-12-02 | FMP_ONLY | — | SPLIT_OR_BONUS 3:1, factor 0.333333 on 2021-12-02 | the detector could have seen this move; check the NSE closes on that date |
| IEX | 2021-12-03 | FMP_ONLY | — | SPLIT_OR_BONUS 3:1, factor 0.333333 on 2021-12-03 | the detector could have seen this move; check the NSE closes on that date |
| SHIVAMAUTO | 2021-12-09 | FMP_ONLY | — | SPLIT_OR_BONUS 537:500, factor 0.931099 on 2021-12-09 | factor 0.9311 is between 0.75 and 1.35: below the detector's threshold |
| BEARDSELL | 2021-12-16 | FMP_ONLY | — | SPLIT_OR_BONUS 107:100, factor 0.934579 on 2021-12-16 | factor 0.9346 is between 0.75 and 1.35: below the detector's threshold |
| QGOLDHALF | 2021-12-16 | FMP_ONLY | — | SPLIT_OR_BONUS 50:1, factor 0.02 on 2021-12-16 | factor 0.02 is not one of the detector's clean ratios |
| MICEL | 2021-12-20 | FMP_ONLY | — | CONSOLIDATION 1:4, factor 4 on 2021-12-20 | the detector could have seen this move; check the NSE closes on that date |
| PTL | 2021-12-23 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2021-12-23 | the detector could have seen this move; check the NSE closes on that date |
| ANDHRSUGAR | 2021-12-30 | FMP_ONLY | — | SPLIT_OR_BONUS 5:1, factor 0.2 on 2021-12-30 | the detector could have seen this move; check the NSE closes on that date |
| BOHRAIND | 2021-12-30 | FMP_ONLY | — | CONSOLIDATION 1:20, factor 20 on 2021-12-30 | the detector could have seen this move; check the NSE closes on that date |
| SETFGOLD | 2022-01-06 | FMP_ONLY | — | SPLIT_OR_BONUS 100:1, factor 0.01 on 2022-01-06 | factor 0.01 is not one of the detector's clean ratios |
| IMFA | 2022-01-07 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2022-01-07 | the detector could have seen this move; check the NSE closes on that date |
| DCI | 2022-01-10 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2022-01-10 | the detector could have seen this move; check the NSE closes on that date |
| IPCALAB | 2022-01-10 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2022-01-10 | the detector could have seen this move; check the NSE closes on that date |
| ONEPOINT | 2022-01-18 | FMP_ONLY | — | SPLIT_OR_BONUS 5:1, factor 0.2 on 2022-01-18 | the detector could have seen this move; check the NSE closes on that date |
| AURIGROW | 2022-01-20 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2022-01-20 | the detector could have seen this move; check the NSE closes on that date |
| AVROIND | 2022-01-27 | FMP_ONLY | — | SPLIT_OR_BONUS 31:10, factor 0.322581 on 2022-01-27 | factor 0.3226 is not one of the detector's clean ratios |
| AAKASH | 2022-02-03 | FMP_ONLY | — | SPLIT_OR_BONUS 10:1, factor 0.1 on 2022-02-03 | the detector could have seen this move; check the NSE closes on that date |
| ESSENTIA | 2022-02-03 | FMP_ONLY | — | SPLIT_OR_BONUS 3:1, factor 0.333333 on 2022-02-03 | the detector could have seen this move; check the NSE closes on that date |
| CROWN | 2022-02-08 | FMP_ONLY | — | SPLIT_OR_BONUS 5:1, factor 0.2 on 2022-02-08 | the detector could have seen this move; check the NSE closes on that date |
| GREENLAM | 2022-02-10 | FMP_ONLY | — | SPLIT_OR_BONUS 5:1, factor 0.2 on 2022-02-10 | the detector could have seen this move; check the NSE closes on that date |
| DEVIT | 2022-02-15 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2022-02-15 | the detector could have seen this move; check the NSE closes on that date |
| JBMA | 2022-02-21 | FMP_ONLY | — | SPLIT_OR_BONUS 5:2, factor 0.4 on 2022-02-21 | factor 0.4 is not one of the detector's clean ratios |
| HGS | 2022-02-22 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2022-02-22 | the detector could have seen this move; check the NSE closes on that date |
| NRL | 2022-02-22 | FMP_ONLY | — | SPLIT_OR_BONUS 11:10, factor 0.909091 on 2022-02-22 | factor 0.9091 is between 0.75 and 1.35: below the detector's threshold |
| SBC | 2022-02-22 | FMP_ONLY | — | SPLIT_OR_BONUS 10:1, factor 0.1 on 2022-02-22 | the detector could have seen this move; check the NSE closes on that date |
| EASEMYTRIP | 2022-02-28 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2022-02-28 | the detector could have seen this move; check the NSE closes on that date |
| PRITI | 2022-03-02 | FMP_ONLY | — | SPLIT_OR_BONUS 4:1, factor 0.25 on 2022-03-02 | the detector could have seen this move; check the NSE closes on that date |
| SUPREMEENG | 2022-03-03 | FMP_ONLY | — | SPLIT_OR_BONUS 10:1, factor 0.1 on 2022-03-03 | the detector could have seen this move; check the NSE closes on that date |
| WOCKPHARMA | 2022-03-08 | FMP_ONLY | — | SPLIT_OR_BONUS 217:200, factor 0.921659 on 2022-03-08 | factor 0.9217 is between 0.75 and 1.35: below the detector's threshold |
| CCAVENUE | 2022-03-14 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2022-03-14 | the detector could have seen this move; check the NSE closes on that date |
| RKFORGE | 2022-03-14 | FMP_ONLY | — | SPLIT_OR_BONUS 5:1, factor 0.2 on 2022-03-14 | the detector could have seen this move; check the NSE closes on that date |
| BCG | 2022-03-15 | FMP_ONLY | — | SPLIT_OR_BONUS 5:3, factor 0.6 on 2022-03-15 | factor 0.6 is not one of the detector's clean ratios |
| RAJRATAN | 2022-03-15 | FMP_ONLY | — | SPLIT_OR_BONUS 5:1, factor 0.2 on 2022-03-15 | the detector could have seen this move; check the NSE closes on that date |
| DRCSYSTEMS | 2022-03-16 | FMP_ONLY | — | SPLIT_OR_BONUS 10:1, factor 0.1 on 2022-03-16 | the detector could have seen this move; check the NSE closes on that date |
| AURIGROW | 2022-03-24 | FMP_ONLY | — | SPLIT_OR_BONUS 10:1, factor 0.1 on 2022-03-24 | the detector could have seen this move; check the NSE closes on that date |
| GOLDIAM | 2022-03-28 | FMP_ONLY | — | SPLIT_OR_BONUS 5:1, factor 0.2 on 2022-03-28 | the detector could have seen this move; check the NSE closes on that date |
| VCL | 2022-03-28 | FMP_ONLY | — | SPLIT_OR_BONUS 5:1, factor 0.2 on 2022-03-28 | the detector could have seen this move; check the NSE closes on that date |
| BHAGCHEM | 2022-04-07 | FMP_ONLY | — | SPLIT_OR_BONUS 1141:1000, factor 0.876424 on 2022-04-07 | factor 0.8764 is between 0.75 and 1.35: below the detector's threshold |
| ASIANTILES | 2022-04-11 | FMP_ONLY | — | SPLIT_OR_BONUS 1337:1000, factor 0.747943 on 2022-04-11 | factor 0.7479 is not one of the detector's clean ratios |
| PCBL | 2022-04-11 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2022-04-11 | the detector could have seen this move; check the NSE closes on that date |
| AURUM | 2022-04-12 | FMP_ONLY | — | SPLIT_OR_BONUS 343:250, factor 0.728863 on 2022-04-12 | factor 0.7289 is not one of the detector's clean ratios |
| DUCON | 2022-04-18 | FMP_ONLY | — | SPLIT_OR_BONUS 11:10, factor 0.909091 on 2022-04-18 | factor 0.9091 is between 0.75 and 1.35: below the detector's threshold |
| JUBLFOOD | 2022-04-19 | FMP_ONLY | — | SPLIT_OR_BONUS 5:1, factor 0.2 on 2022-04-19 | the detector could have seen this move; check the NSE closes on that date |
| ESSENTIA | 2022-05-09 | FMP_ONLY | — | SPLIT_OR_BONUS 529:500, factor 0.94518 on 2022-05-09 | factor 0.9452 is between 0.75 and 1.35: below the detector's threshold |
| BBOX | 2022-05-13 | FMP_ONLY | — | SPLIT_OR_BONUS 5:1, factor 0.2 on 2022-05-13 | the detector could have seen this move; check the NSE closes on that date |
| BLS | 2022-05-13 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2022-05-13 | the detector could have seen this move; check the NSE closes on that date |
| VINNY | 2022-05-26 | FMP_ONLY | — | SPLIT_OR_BONUS 11:10, factor 0.909091 on 2022-05-26 | factor 0.9091 is between 0.75 and 1.35: below the detector's threshold |
| AUBANK | 2022-06-09 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2022-06-09 | the detector could have seen this move; check the NSE closes on that date |
| COSMOFIRST | 2022-06-16 | FMP_ONLY | — | SPLIT_OR_BONUS 3:2, factor 0.666667 on 2022-06-16 | the detector could have seen this move; check the NSE closes on that date |
| OSIAHYPER | 2022-06-20 | FMP_ONLY | — | SPLIT_OR_BONUS 8:5, factor 0.625 on 2022-06-20 | factor 0.625 is not one of the detector's clean ratios |
| NAVKARURB | 2022-06-23 | FMP_ONLY | — | SPLIT_OR_BONUS 5:1, factor 0.2 on 2022-06-23 | the detector could have seen this move; check the NSE closes on that date |
| NAZARA | 2022-06-24 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2022-06-24 | the detector could have seen this move; check the NSE closes on that date |
| SALASAR | 2022-06-27 | FMP_ONLY | — | SPLIT_OR_BONUS 10:1, factor 0.1 on 2022-06-27 | the detector could have seen this move; check the NSE closes on that date |
| WAAREEINDO | 2022-06-27 | FMP_ONLY | — | CONSOLIDATION 1:100, factor 100 on 2022-06-27 | factor 100 is not one of the detector's clean ratios |
| PAISALO | 2022-06-30 | FMP_ONLY | — | SPLIT_OR_BONUS 10:1, factor 0.1 on 2022-06-30 | the detector could have seen this move; check the NSE closes on that date |
| XPROINDIA | 2022-07-01 | FMP_ONLY | — | SPLIT_OR_BONUS 3:2, factor 0.666667 on 2022-07-01 | the detector could have seen this move; check the NSE closes on that date |
| UNOMINDA | 2022-07-07 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2022-07-07 | the detector could have seen this move; check the NSE closes on that date |
| GMMPFAUDLR | 2022-07-11 | FMP_ONLY | — | SPLIT_OR_BONUS 3:1, factor 0.333333 on 2022-07-11 | the detector could have seen this move; check the NSE closes on that date |
| URAVIDEF | 2022-07-11 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2022-07-11 | the detector could have seen this move; check the NSE closes on that date |
| STEELXIND | 2022-07-12 | FMP_ONLY | — | SPLIT_OR_BONUS 10:1, factor 0.1 on 2022-07-12 | the detector could have seen this move; check the NSE closes on that date |
| SONAMLTD | 2022-07-14 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2022-07-14 | the detector could have seen this move; check the NSE closes on that date |
| HNDFDS | 2022-07-21 | FMP_ONLY | — | SPLIT_OR_BONUS 5:1, factor 0.2 on 2022-07-21 | the detector could have seen this move; check the NSE closes on that date |
| HARDWYN | 2022-07-25 | FMP_ONLY | — | SPLIT_OR_BONUS 3:2, factor 0.666667 on 2022-07-25 | the detector could have seen this move; check the NSE closes on that date |
| MAXIND | 2022-07-26 | FMP_ONLY | — | CONSOLIDATION 4:5, factor 1.25 on 2022-07-26 | factor 1.25 is between 0.75 and 1.35: below the detector's threshold |
| TATASTEEL | 2022-07-28 | FMP_ONLY | — | SPLIT_OR_BONUS 10:1, factor 0.1 on 2022-07-28 | the detector could have seen this move; check the NSE closes on that date |
| RECLTD | 2022-08-17 | FMP_ONLY | — | SPLIT_OR_BONUS 4:3, factor 0.75 on 2022-08-17 | factor 0.75 is not one of the detector's clean ratios |
| MGEL | 2022-08-18 | FMP_ONLY | — | SPLIT_OR_BONUS 5:1, factor 0.2 on 2022-08-18 | the detector could have seen this move; check the NSE closes on that date |
| COASTCORP | 2022-08-25 | FMP_ONLY | — | SPLIT_OR_BONUS 527:500, factor 0.948767 on 2022-08-25 | factor 0.9488 is between 0.75 and 1.35: below the detector's threshold |
| RAMASTEEL | 2022-08-25 | FMP_ONLY | — | SPLIT_OR_BONUS 5:1, factor 0.2 on 2022-08-25 | the detector could have seen this move; check the NSE closes on that date |
| KRITIKA | 2022-08-29 | FMP_ONLY | — | SPLIT_OR_BONUS 5:1, factor 0.2 on 2022-08-29 | the detector could have seen this move; check the NSE closes on that date |
| ATALREAL | 2022-09-01 | FMP_ONLY | — | SPLIT_OR_BONUS 3:1, factor 0.333333 on 2022-09-01 | the detector could have seen this move; check the NSE closes on that date |
| SOTL | 2022-09-01 | FMP_ONLY | — | SPLIT_OR_BONUS 5:1, factor 0.2 on 2022-09-01 | the detector could have seen this move; check the NSE closes on that date |
| PAVNAIND | 2022-09-05 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2022-09-05 | the detector could have seen this move; check the NSE closes on that date |
| DANGEE | 2022-09-06 | FMP_ONLY | — | SPLIT_OR_BONUS 10:1, factor 0.1 on 2022-09-06 | the detector could have seen this move; check the NSE closes on that date |
| BANSWRAS | 2022-09-08 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2022-09-08 | the detector could have seen this move; check the NSE closes on that date |
| SONATSOFTW | 2022-09-08 | FMP_ONLY | — | SPLIT_OR_BONUS 4:3, factor 0.75 on 2022-09-08 | factor 0.75 is not one of the detector's clean ratios |
| AAATECH | 2022-09-13 | FMP_ONLY | — | SPLIT_OR_BONUS 3:2, factor 0.666667 on 2022-09-13 | the detector could have seen this move; check the NSE closes on that date |
| BAJAJFINSV | 2022-09-13 | FMP_ONLY | — | SPLIT_OR_BONUS 5:1, factor 0.2 on 2022-09-13 | the detector could have seen this move; check the NSE closes on that date |
| DIACABS | 2022-09-14 | FMP_ONLY | — | CONSOLIDATION 1:100, factor 100 on 2022-09-14 | factor 100 is not one of the detector's clean ratios |
| LIBAS | 2022-09-15 | FMP_ONLY | — | SPLIT_OR_BONUS 44:41, factor 0.931818 on 2022-09-15 | factor 0.9318 is between 0.75 and 1.35: below the detector's threshold |
| ECLERX | 2022-09-21 | FMP_ONLY | — | SPLIT_OR_BONUS 3:2, factor 0.666667 on 2022-09-21 | the detector could have seen this move; check the NSE closes on that date |
| CHOICEIN | 2022-09-22 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2022-09-22 | the detector could have seen this move; check the NSE closes on that date |
| BSHSL | 2022-09-23 | FMP_ONLY | — | SPLIT_OR_BONUS 10:1, factor 0.1 on 2022-09-23 | the detector could have seen this move; check the NSE closes on that date |
| BTML | 2022-09-23 | FMP_ONLY | — | SPLIT_OR_BONUS 5:1, factor 0.2 on 2022-09-23 | the detector could have seen this move; check the NSE closes on that date |
| RUBYMILLS | 2022-09-23 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2022-09-23 | the detector could have seen this move; check the NSE closes on that date |
| SAKSOFT | 2022-09-23 | FMP_ONLY | — | SPLIT_OR_BONUS 10:1, factor 0.1 on 2022-09-23 | the detector could have seen this move; check the NSE closes on that date |
| BHARATGEAR | 2022-09-27 | FMP_ONLY | — | SPLIT_OR_BONUS 3:2, factor 0.666667 on 2022-09-27 | the detector could have seen this move; check the NSE closes on that date |
| LANDSMILL | 2022-09-28 | FMP_ONLY | — | SPLIT_OR_BONUS 10:1, factor 0.1 on 2022-09-28 | the detector could have seen this move; check the NSE closes on that date |
| RAMRAT | 2022-09-28 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2022-09-28 | the detector could have seen this move; check the NSE closes on that date |
| INSECTICID | 2022-09-30 | FMP_ONLY | — | SPLIT_OR_BONUS 3:2, factor 0.666667 on 2022-09-30 | the detector could have seen this move; check the NSE closes on that date |
| SUZLON | 2022-10-03 | FMP_ONLY | — | SPLIT_OR_BONUS 1089:1000, factor 0.918274 on 2022-10-03 | factor 0.9183 is between 0.75 and 1.35: below the detector's threshold |
| AHLEAST | 2022-10-06 | FMP_ONLY | — | SPLIT_OR_BONUS 3:2, factor 0.666667 on 2022-10-06 | the detector could have seen this move; check the NSE closes on that date |
| AJOONI | 2022-10-07 | FMP_ONLY | — | SPLIT_OR_BONUS 5:1, factor 0.2 on 2022-10-07 | the detector could have seen this move; check the NSE closes on that date |
| RUCHIRA | 2022-10-10 | FMP_ONLY | — | SPLIT_OR_BONUS 11:10, factor 0.909091 on 2022-10-10 | factor 0.9091 is between 0.75 and 1.35: below the detector's threshold |
| SIGMA | 2022-10-10 | FMP_ONLY | — | SPLIT_OR_BONUS 5:2, factor 0.4 on 2022-10-10 | factor 0.4 is not one of the detector's clean ratios |
| SVLL | 2022-10-11 | FMP_ONLY | — | SPLIT_OR_BONUS 3:2, factor 0.666667 on 2022-10-11 | the detector could have seen this move; check the NSE closes on that date |
| LATTEYS | 2022-10-12 | FMP_ONLY | — | SPLIT_OR_BONUS 5:2, factor 0.4 on 2022-10-12 | factor 0.4 is not one of the detector's clean ratios |
| SBCL | 2022-10-12 | FMP_ONLY | — | SPLIT_OR_BONUS 3:2, factor 0.666667 on 2022-10-12 | the detector could have seen this move; check the NSE closes on that date |
| SECMARK | 2022-10-12 | FMP_ONLY | — | SPLIT_OR_BONUS 5:2, factor 0.4 on 2022-10-12 | factor 0.4 is not one of the detector's clean ratios |
| SUVEN | 2022-10-17 | FMP_ONLY | — | SPLIT_OR_BONUS 217:200, factor 0.921659 on 2022-10-17 | factor 0.9217 is between 0.75 and 1.35: below the detector's threshold |
| HLEGLAS | 2022-10-18 | FMP_ONLY | — | SPLIT_OR_BONUS 5:1, factor 0.2 on 2022-10-18 | the detector could have seen this move; check the NSE closes on that date |
| GLOBAL | 2022-10-19 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2022-10-19 | the detector could have seen this move; check the NSE closes on that date |
| TPLPLASTEH | 2022-10-19 | FMP_ONLY | — | SPLIT_OR_BONUS 5:1, factor 0.2 on 2022-10-19 | the detector could have seen this move; check the NSE closes on that date |
| HILTON | 2022-10-20 | FMP_ONLY | — | SPLIT_OR_BONUS 1063:1000, factor 0.940734 on 2022-10-20 | factor 0.9407 is between 0.75 and 1.35: below the detector's threshold |
| DIL | 2022-10-27 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2022-10-27 | the detector could have seen this move; check the NSE closes on that date |
| KSHITIJPOL | 2022-10-27 | FMP_ONLY | — | SPLIT_OR_BONUS 5:1, factor 0.2 on 2022-10-27 | the detector could have seen this move; check the NSE closes on that date |
| SIKKO | 2022-10-28 | FMP_ONLY | — | SPLIT_OR_BONUS 3:2, factor 0.666667 on 2022-10-28 | the detector could have seen this move; check the NSE closes on that date |
| TFL | 2022-11-04 | FMP_ONLY | — | SPLIT_OR_BONUS 109:100, factor 0.917431 on 2022-11-04 | factor 0.9174 is between 0.75 and 1.35: below the detector's threshold |
| NYKAA | 2022-11-10 | FMP_ONLY | — | SPLIT_OR_BONUS 6:1, factor 0.166667 on 2022-11-10 | the detector could have seen this move; check the NSE closes on that date |
| GPTINFRA | 2022-11-11 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2022-11-11 | the detector could have seen this move; check the NSE closes on that date |
| COMPINFO | 2022-11-14 | FMP_ONLY | — | SPLIT_OR_BONUS 517:500, factor 0.967118 on 2022-11-14 | factor 0.9671 is between 0.75 and 1.35: below the detector's threshold |
| MSUMI | 2022-11-16 | FMP_ONLY | — | SPLIT_OR_BONUS 7:5, factor 0.714286 on 2022-11-16 | factor 0.7143 is not one of the detector's clean ratios |
| EASEMYTRIP | 2022-11-21 | FMP_ONLY | — | SPLIT_OR_BONUS 4:1, factor 0.25 on 2022-11-21 | the detector could have seen this move; check the NSE closes on that date |
| AJOONI | 2022-11-25 | FMP_ONLY | — | SPLIT_OR_BONUS 567:500, factor 0.881834 on 2022-11-25 | factor 0.8818 is between 0.75 and 1.35: below the detector's threshold |
| DEVIT | 2022-11-25 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2022-11-25 | the detector could have seen this move; check the NSE closes on that date |
| RAJMET | 2022-11-30 | FMP_ONLY | — | SPLIT_OR_BONUS 10:1, factor 0.1 on 2022-11-30 | the detector could have seen this move; check the NSE closes on that date |
| LIKHITHA | 2022-12-02 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2022-12-02 | the detector could have seen this move; check the NSE closes on that date |
| HATSUN | 2022-12-07 | FMP_ONLY | — | SPLIT_OR_BONUS 509:500, factor 0.982318 on 2022-12-07 | factor 0.9823 is between 0.75 and 1.35: below the detector's threshold |
| BLS | 2022-12-08 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2022-12-08 | the detector could have seen this move; check the NSE closes on that date |
| AKG | 2022-12-16 | FMP_ONLY | — | SPLIT_OR_BONUS 1129:500, factor 0.44287 on 2022-12-16 | factor 0.4429 is not one of the detector's clean ratios |
| APCL | 2022-12-16 | FMP_ONLY | — | SPLIT_OR_BONUS 133:125, factor 0.93985 on 2022-12-16 | factor 0.9398 is between 0.75 and 1.35: below the detector's threshold |
| CLEDUCATE | 2022-12-16 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2022-12-16 | the detector could have seen this move; check the NSE closes on that date |
| RSWM | 2022-12-16 | FMP_ONLY | — | SPLIT_OR_BONUS 39:25, factor 0.641026 on 2022-12-16 | factor 0.641 is not one of the detector's clean ratios |
| PRECWIRE | 2022-12-22 | FMP_ONLY | — | SPLIT_OR_BONUS 3:2, factor 0.666667 on 2022-12-22 | the detector could have seen this move; check the NSE closes on that date |
| SHALBY | 2022-12-22 | FMP_ONLY | — | SPLIT_OR_BONUS 6:5, factor 0.833333 on 2022-12-22 | factor 0.8333 is between 0.75 and 1.35: below the detector's threshold |
| ZIMLAB | 2022-12-22 | FMP_ONLY | — | SPLIT_OR_BONUS 3:1, factor 0.333333 on 2022-12-22 | the detector could have seen this move; check the NSE closes on that date |
| NRL | 2022-12-23 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2022-12-23 | the detector could have seen this move; check the NSE closes on that date |
| FILATEX | 2022-12-27 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2022-12-27 | the detector could have seen this move; check the NSE closes on that date |
| RAMASTEEL | 2023-01-06 | FMP_ONLY | — | SPLIT_OR_BONUS 5:1, factor 0.2 on 2023-01-06 | the detector could have seen this move; check the NSE closes on that date |
| JETFREIGHT | 2023-01-11 | FMP_ONLY | — | SPLIT_OR_BONUS 579:500, factor 0.863558 on 2023-01-11 | factor 0.8636 is between 0.75 and 1.35: below the detector's threshold |
| INDOWIND | 2023-01-13 | FMP_ONLY | — | SPLIT_OR_BONUS 134:125, factor 0.932836 on 2023-01-13 | factor 0.9328 is between 0.75 and 1.35: below the detector's threshold |
| AARTISURF | 2023-01-17 | FMP_ONLY | — | SPLIT_OR_BONUS 203:200, factor 0.985222 on 2023-01-17 | factor 0.9852 is between 0.75 and 1.35: below the detector's threshold |
| KPIGREEN | 2023-01-18 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2023-01-18 | the detector could have seen this move; check the NSE closes on that date |
| HERITGFOOD | 2023-01-20 | FMP_ONLY | — | SPLIT_OR_BONUS 1971:1000, factor 0.507357 on 2023-01-20 | the detector could have seen this move; check the NSE closes on that date |
| SHRADHA | 2023-01-20 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2023-01-20 | the detector could have seen this move; check the NSE closes on that date |
| MKPL | 2023-02-03 | FMP_ONLY | — | SPLIT_OR_BONUS 3:1, factor 0.333333 on 2023-02-03 | the detector could have seen this move; check the NSE closes on that date |
| SERVOTECH | 2023-02-03 | FMP_ONLY | — | SPLIT_OR_BONUS 5:1, factor 0.2 on 2023-02-03 | the detector could have seen this move; check the NSE closes on that date |
| PATELENG | 2023-02-06 | FMP_ONLY | — | SPLIT_OR_BONUS 549:500, factor 0.910747 on 2023-02-06 | factor 0.9107 is between 0.75 and 1.35: below the detector's threshold |
| ROML | 2023-02-09 | FMP_ONLY | — | SPLIT_OR_BONUS 683:500, factor 0.732064 on 2023-02-09 | factor 0.7321 is not one of the detector's clean ratios |
| LATTEYS | 2023-02-10 | FMP_ONLY | — | SPLIT_OR_BONUS 5:1, factor 0.2 on 2023-02-10 | the detector could have seen this move; check the NSE closes on that date |
| MITTAL | 2023-02-13 | FMP_ONLY | — | SPLIT_OR_BONUS 539:500, factor 0.927644 on 2023-02-13 | factor 0.9276 is between 0.75 and 1.35: below the detector's threshold |
| ACCURACY | 2023-02-15 | FMP_ONLY | — | SPLIT_OR_BONUS 10:1, factor 0.1 on 2023-02-15 | the detector could have seen this move; check the NSE closes on that date |
| VCL | 2023-02-15 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2023-02-15 | the detector could have seen this move; check the NSE closes on that date |
| CGCL | 2023-02-17 | FMP_ONLY | — | SPLIT_OR_BONUS 1057:1000, factor 0.946074 on 2023-02-17 | factor 0.9461 is between 0.75 and 1.35: below the detector's threshold |
| IRB | 2023-02-22 | FMP_ONLY | — | SPLIT_OR_BONUS 10:1, factor 0.1 on 2023-02-22 | the detector could have seen this move; check the NSE closes on that date |
| DOLPHIN | 2023-02-24 | FMP_ONLY | — | CONSOLIDATION 1:80, factor 80 on 2023-02-24 | factor 80 is not one of the detector's clean ratios |
| VINNY | 2023-02-24 | FMP_ONLY | — | SPLIT_OR_BONUS 23:10, factor 0.434783 on 2023-02-24 | factor 0.4348 is not one of the detector's clean ratios |
| 360ONE | 2023-03-02 | RATIO_MISMATCH | SPLIT_OR_BONUS price ratio 0.25 (HIGH) | SPLIT_OR_BONUS 2:1, factor 0.5 on 2023-03-02 | same ex-date, factors differ by more than 2.5% |
| ACL | 2023-03-03 | FMP_ONLY | — | CONSOLIDATION 1:20, factor 20 on 2023-03-03 | the detector could have seen this move; check the NSE closes on that date |
| OSIAHYPER | 2023-03-13 | FMP_ONLY | — | SPLIT_OR_BONUS 10:1, factor 0.1 on 2023-03-13 | the detector could have seen this move; check the NSE closes on that date |
| ASTRAL | 2023-03-14 | FMP_ONLY | — | SPLIT_OR_BONUS 4:3, factor 0.75 on 2023-03-14 | factor 0.75 is not one of the detector's clean ratios |
| MEDICO | 2023-03-16 | FMP_ONLY | — | SPLIT_OR_BONUS 5:1, factor 0.2 on 2023-03-16 | the detector could have seen this move; check the NSE closes on that date |
| PNBHOUSING | 2023-04-05 | FMP_ONLY | — | SPLIT_OR_BONUS 1207:1000, factor 0.8285 on 2023-04-05 | factor 0.8285 is between 0.75 and 1.35: below the detector's threshold |
| MUFIN | 2023-04-13 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2023-04-13 | the detector could have seen this move; check the NSE closes on that date |
| RUSHIL | 2023-04-13 | FMP_ONLY | — | SPLIT_OR_BONUS 563:500, factor 0.888099 on 2023-04-13 | factor 0.8881 is between 0.75 and 1.35: below the detector's threshold |
| TPHQ | 2023-04-18 | FMP_ONLY | — | SPLIT_OR_BONUS 1421:1000, factor 0.70373 on 2023-04-18 | factor 0.7037 is not one of the detector's clean ratios |
| TIPSMUSIC | 2023-04-21 | FMP_ONLY | — | SPLIT_OR_BONUS 10:1, factor 0.1 on 2023-04-21 | the detector could have seen this move; check the NSE closes on that date |
| GOYALALUM | 2023-04-25 | FMP_ONLY | — | SPLIT_OR_BONUS 10:1, factor 0.1 on 2023-04-25 | the detector could have seen this move; check the NSE closes on that date |
| APOLLO | 2023-05-04 | FMP_ONLY | — | SPLIT_OR_BONUS 10:1, factor 0.1 on 2023-05-04 | the detector could have seen this move; check the NSE closes on that date |
| SIRCA | 2023-05-11 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2023-05-11 | the detector could have seen this move; check the NSE closes on that date |
| SRPL | 2023-05-19 | FMP_ONLY | — | SPLIT_OR_BONUS 10:1, factor 0.1 on 2023-05-19 | the detector could have seen this move; check the NSE closes on that date |
| RADHIKAJWE | 2023-05-26 | FMP_ONLY | — | SPLIT_OR_BONUS 5:1, factor 0.2 on 2023-05-26 | the detector could have seen this move; check the NSE closes on that date |
| VSSL | 2023-05-26 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2023-05-26 | the detector could have seen this move; check the NSE closes on that date |
| SHREERAMA | 2023-05-30 | FMP_ONLY | — | SPLIT_OR_BONUS 1141:1000, factor 0.876424 on 2023-05-30 | factor 0.8764 is between 0.75 and 1.35: below the detector's threshold |
| LODHA | 2023-05-31 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2023-05-31 | the detector could have seen this move; check the NSE closes on that date |
| DIL | 2023-06-01 | FMP_ONLY | — | SPLIT_OR_BONUS 1031:1000, factor 0.969932 on 2023-06-01 | factor 0.9699 is between 0.75 and 1.35: below the detector's threshold |
| NECCLTD | 2023-06-02 | FMP_ONLY | — | SPLIT_OR_BONUS 1079:1000, factor 0.926784 on 2023-06-02 | factor 0.9268 is between 0.75 and 1.35: below the detector's threshold |
| HARDWYN | 2023-06-05 | FMP_ONLY | — | SPLIT_OR_BONUS 10:1, factor 0.1 on 2023-06-05 | the detector could have seen this move; check the NSE closes on that date |
| IONEXCHANG | 2023-06-12 | FMP_ONLY | — | SPLIT_OR_BONUS 10:1, factor 0.1 on 2023-06-12 | the detector could have seen this move; check the NSE closes on that date |
| BLUESTARCO | 2023-06-20 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2023-06-20 | the detector could have seen this move; check the NSE closes on that date |
| GULPOLY | 2023-06-21 | FMP_ONLY | — | SPLIT_OR_BONUS 6:5, factor 0.833333 on 2023-06-21 | factor 0.8333 is between 0.75 and 1.35: below the detector's threshold |
| AKI | 2023-06-22 | FMP_ONLY | — | SPLIT_OR_BONUS 5:1, factor 0.2 on 2023-06-22 | the detector could have seen this move; check the NSE closes on that date |
| DDEVPLSTIK | 2023-06-30 | FMP_ONLY | — | SPLIT_OR_BONUS 11:10, factor 0.909091 on 2023-06-30 | factor 0.9091 is between 0.75 and 1.35: below the detector's threshold |
| KANSAINER | 2023-07-04 | FMP_ONLY | — | SPLIT_OR_BONUS 3:2, factor 0.666667 on 2023-07-04 | the detector could have seen this move; check the NSE closes on that date |
| BEPL | 2023-07-05 | FMP_ONLY | — | SPLIT_OR_BONUS 3:2, factor 0.666667 on 2023-07-05 | the detector could have seen this move; check the NSE closes on that date |
| SADHNANIQ | 2023-07-05 | FMP_ONLY | — | SPLIT_OR_BONUS 11:9, factor 0.818182 on 2023-07-05 | factor 0.8182 is between 0.75 and 1.35: below the detector's threshold |
| SRPL | 2023-07-06 | FMP_ONLY | — | SPLIT_OR_BONUS 6:5, factor 0.833333 on 2023-07-06 | factor 0.8333 is between 0.75 and 1.35: below the detector's threshold |
| MUFIN | 2023-07-07 | FMP_ONLY | — | SPLIT_OR_BONUS 3:1, factor 0.333333 on 2023-07-07 | the detector could have seen this move; check the NSE closes on that date |
| APTECHT | 2023-07-14 | FMP_ONLY | — | SPLIT_OR_BONUS 7:5, factor 0.714286 on 2023-07-14 | factor 0.7143 is not one of the detector's clean ratios |
| THANGAMAYL | 2023-07-17 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2023-07-17 | the detector could have seen this move; check the NSE closes on that date |
| ANMOL | 2023-07-18 | FMP_ONLY | — | SPLIT_OR_BONUS 5:1, factor 0.2 on 2023-07-18 | the detector could have seen this move; check the NSE closes on that date |
| NDRAUTO | 2023-07-24 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2023-07-24 | the detector could have seen this move; check the NSE closes on that date |
| SHRIPISTON | 2023-07-24 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2023-07-24 | the detector could have seen this move; check the NSE closes on that date |
| VCL | 2023-07-24 | FMP_ONLY | — | SPLIT_OR_BONUS 263:250, factor 0.95057 on 2023-07-24 | factor 0.9506 is between 0.75 and 1.35: below the detector's threshold |
| MAANALU | 2023-07-27 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2023-07-27 | the detector could have seen this move; check the NSE closes on that date |
| SERVOTECH | 2023-07-28 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2023-07-28 | the detector could have seen this move; check the NSE closes on that date |
| AKSHAR | 2023-07-31 | FMP_ONLY | — | SPLIT_OR_BONUS 10:1, factor 0.1 on 2023-07-31 | the detector could have seen this move; check the NSE closes on that date |
| KAMOPAINTS | 2023-08-01 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2023-08-01 | the detector could have seen this move; check the NSE closes on that date |
| PPLPHARMA | 2023-08-02 | FMP_ONLY | — | SPLIT_OR_BONUS 1023:1000, factor 0.977517 on 2023-08-02 | factor 0.9775 is between 0.75 and 1.35: below the detector's threshold |
| IRISDOREME | 2023-08-11 | FMP_ONLY | — | SPLIT_OR_BONUS 5:1, factor 0.2 on 2023-08-11 | the detector could have seen this move; check the NSE closes on that date |
| EFCIL | 2023-08-18 | FMP_ONLY | — | SPLIT_OR_BONUS 5:1, factor 0.2 on 2023-08-18 | the detector could have seen this move; check the NSE closes on that date |
| GREENPOWER | 2023-08-18 | FMP_ONLY | — | SPLIT_OR_BONUS 543:500, factor 0.92081 on 2023-08-18 | factor 0.9208 is between 0.75 and 1.35: below the detector's threshold |
| OSWALSEEDS | 2023-08-18 | FMP_ONLY | — | SPLIT_OR_BONUS 5:1, factor 0.2 on 2023-08-18 | the detector could have seen this move; check the NSE closes on that date |
| GNA | 2023-09-01 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2023-09-01 | the detector could have seen this move; check the NSE closes on that date |
| NGIL | 2023-09-05 | FMP_ONLY | — | SPLIT_OR_BONUS 511:500, factor 0.978474 on 2023-09-05 | factor 0.9785 is between 0.75 and 1.35: below the detector's threshold |
| JTLIND | 2023-09-07 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2023-09-07 | the detector could have seen this move; check the NSE closes on that date |
| ADFFOODS | 2023-09-11 | FMP_ONLY | — | SPLIT_OR_BONUS 5:1, factor 0.2 on 2023-09-11 | the detector could have seen this move; check the NSE closes on that date |
| POWERGRID | 2023-09-12 | FMP_ONLY | — | SPLIT_OR_BONUS 4:3, factor 0.75 on 2023-09-12 | factor 0.75 is not one of the detector's clean ratios |
| SARVESHWAR | 2023-09-15 | FMP_ONLY | — | SPLIT_OR_BONUS 3:1, factor 0.333333 on 2023-09-15 | the detector could have seen this move; check the NSE closes on that date |
| PFC | 2023-09-21 | FMP_ONLY | — | SPLIT_OR_BONUS 5:4, factor 0.8 on 2023-09-21 | factor 0.8 is between 0.75 and 1.35: below the detector's threshold |
| BERGEPAINT | 2023-09-22 | FMP_ONLY | — | SPLIT_OR_BONUS 6:5, factor 0.833333 on 2023-09-22 | factor 0.8333 is between 0.75 and 1.35: below the detector's threshold |
| BHANDARI | 2023-09-22 | FMP_ONLY | — | SPLIT_OR_BONUS 259:250, factor 0.965251 on 2023-09-22 | factor 0.9653 is between 0.75 and 1.35: below the detector's threshold |
| FOCUS | 2023-10-06 | FMP_ONLY | — | SPLIT_OR_BONUS 5:1, factor 0.2 on 2023-10-06 | the detector could have seen this move; check the NSE closes on that date |
| SURYAROSNI | 2023-10-06 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2023-10-06 | the detector could have seen this move; check the NSE closes on that date |
| SIGACHI | 2023-10-09 | FMP_ONLY | — | SPLIT_OR_BONUS 10:1, factor 0.1 on 2023-10-09 | the detector could have seen this move; check the NSE closes on that date |
| GENSOL | 2023-10-17 | FMP_ONLY | — | SPLIT_OR_BONUS 3:1, factor 0.333333 on 2023-10-17 | the detector could have seen this move; check the NSE closes on that date |
| GEEKAYWIRE | 2023-10-23 | FMP_ONLY | — | SPLIT_OR_BONUS 5:1, factor 0.2 on 2023-10-23 | the detector could have seen this move; check the NSE closes on that date |
| JAYBARMARU | 2023-10-26 | FMP_ONLY | — | SPLIT_OR_BONUS 5:2, factor 0.4 on 2023-10-26 | factor 0.4 is not one of the detector's clean ratios |
| TALBROAUTO | 2023-10-27 | FMP_ONLY | — | SPLIT_OR_BONUS 5:1, factor 0.2 on 2023-10-27 | the detector could have seen this move; check the NSE closes on that date |
| CANTABIL | 2023-11-02 | FMP_ONLY | — | SPLIT_OR_BONUS 5:1, factor 0.2 on 2023-11-02 | the detector could have seen this move; check the NSE closes on that date |
| UEL | 2023-11-03 | FMP_ONLY | — | CONSOLIDATION 3:2000, factor 666.667 on 2023-11-03 | factor 666.7 is not one of the detector's clean ratios |
| DPWIRES | 2023-11-08 | FMP_ONLY | — | SPLIT_OR_BONUS 8:7, factor 0.875 on 2023-11-08 | factor 0.875 is between 0.75 and 1.35: below the detector's threshold |
| HINDCON | 2023-11-10 | FMP_ONLY | — | SPLIT_OR_BONUS 5:1, factor 0.2 on 2023-11-10 | the detector could have seen this move; check the NSE closes on that date |
| ATALREAL | 2023-11-16 | FMP_ONLY | — | SPLIT_OR_BONUS 5:1, factor 0.2 on 2023-11-16 | the detector could have seen this move; check the NSE closes on that date |
| SHAILY | 2023-11-23 | FMP_ONLY | — | SPLIT_OR_BONUS 5:1, factor 0.2 on 2023-11-23 | the detector could have seen this move; check the NSE closes on that date |
| SAFARI | 2023-12-12 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2023-12-12 | the detector could have seen this move; check the NSE closes on that date |
| SONATSOFTW | 2023-12-12 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2023-12-12 | the detector could have seen this move; check the NSE closes on that date |
| LLOYDSENGG | 2023-12-14 | FMP_ONLY | — | SPLIT_OR_BONUS 1039:1000, factor 0.962464 on 2023-12-14 | factor 0.9625 is between 0.75 and 1.35: below the detector's threshold |
| TPHQ | 2023-12-14 | FMP_ONLY | — | SPLIT_OR_BONUS 10:1, factor 0.1 on 2023-12-14 | the detector could have seen this move; check the NSE closes on that date |
| KRITIKA | 2023-12-19 | FMP_ONLY | — | SPLIT_OR_BONUS 3:1, factor 0.333333 on 2023-12-19 | the detector could have seen this move; check the NSE closes on that date |
| AXITA | 2023-12-22 | FMP_ONLY | — | SPLIT_OR_BONUS 4:3, factor 0.75 on 2023-12-22 | factor 0.75 is not one of the detector's clean ratios |
| HMAAGRO | 2023-12-29 | FMP_ONLY | — | SPLIT_OR_BONUS 10:1, factor 0.1 on 2023-12-29 | the detector could have seen this move; check the NSE closes on that date |
| ALLCARGO | 2024-01-02 | FMP_ONLY | — | SPLIT_OR_BONUS 4:1, factor 0.25 on 2024-01-02 | the detector could have seen this move; check the NSE closes on that date |
| PGIL | 2024-01-05 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2024-01-05 | the detector could have seen this move; check the NSE closes on that date |
| COCHINSHIP | 2024-01-10 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2024-01-10 | the detector could have seen this move; check the NSE closes on that date |
| ESSENTIA | 2024-01-11 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2024-01-11 | the detector could have seen this move; check the NSE closes on that date |
| KAUSHALYA | 2024-01-12 | FMP_ONLY | — | CONSOLIDATION 1:100, factor 100 on 2024-01-12 | factor 100 is not one of the detector's clean ratios |
| NEWGEN | 2024-01-12 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2024-01-12 | the detector could have seen this move; check the NSE closes on that date |
| SKIPPER | 2024-01-12 | FMP_ONLY | — | SPLIT_OR_BONUS 1023:1000, factor 0.977517 on 2024-01-12 | factor 0.9775 is between 0.75 and 1.35: below the detector's threshold |
| ADROITINFO | 2024-01-19 | FMP_ONLY | — | SPLIT_OR_BONUS 359:250, factor 0.696379 on 2024-01-19 | factor 0.6964 is not one of the detector's clean ratios |
| SBC | 2024-01-19 | FMP_ONLY | — | SPLIT_OR_BONUS 3:2, factor 0.666667 on 2024-01-19 | the detector could have seen this move; check the NSE closes on that date |
| ZEEL | 2024-01-23 | LEDGER_ONLY | SPLIT_OR_BONUS price ratio 0.666667 (HIGH) | — | no FMP share-count row for this instrument within 5 days |
| AQYLON | 2024-01-24 | FMP_ONLY | — | CONSOLIDATION 1:100, factor 100 on 2024-01-24 | factor 100 is not one of the detector's clean ratios |
| DOLPHIN | 2024-01-25 | FMP_ONLY | — | SPLIT_OR_BONUS 10:1, factor 0.1 on 2024-01-25 | the detector could have seen this move; check the NSE closes on that date |
| MAGNUM | 2024-01-25 | FMP_ONLY | — | SPLIT_OR_BONUS 1047:1000, factor 0.95511 on 2024-01-25 | factor 0.9551 is between 0.75 and 1.35: below the detector's threshold |
| KANANIIND | 2024-01-30 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2024-01-30 | the detector could have seen this move; check the NSE closes on that date |
| SALASAR | 2024-02-01 | FMP_ONLY | — | SPLIT_OR_BONUS 5:1, factor 0.2 on 2024-02-01 | the detector could have seen this move; check the NSE closes on that date |
| SAMMAANCAP | 2024-02-01 | FMP_ONLY | — | SPLIT_OR_BONUS 1121:1000, factor 0.892061 on 2024-02-01 | factor 0.8921 is between 0.75 and 1.35: below the detector's threshold |
| NPST | 2024-02-02 | FMP_ONLY | — | SPLIT_OR_BONUS 3:1, factor 0.333333 on 2024-02-02 | the detector could have seen this move; check the NSE closes on that date |
| OSWALSEEDS | 2024-02-02 | FMP_ONLY | — | SPLIT_OR_BONUS 6:5, factor 0.833333 on 2024-02-02 | factor 0.8333 is between 0.75 and 1.35: below the detector's threshold |
| SANDUMA | 2024-02-02 | FMP_ONLY | — | SPLIT_OR_BONUS 6:1, factor 0.166667 on 2024-02-02 | the detector could have seen this move; check the NSE closes on that date |
| AKSHAR | 2024-02-15 | FMP_ONLY | — | SPLIT_OR_BONUS 6:5, factor 0.833333 on 2024-02-15 | factor 0.8333 is between 0.75 and 1.35: below the detector's threshold |
| KPIGREEN | 2024-02-15 | FMP_ONLY | — | SPLIT_OR_BONUS 3:2, factor 0.666667 on 2024-02-15 | the detector could have seen this move; check the NSE closes on that date |
| CHOICEIN | 2024-02-20 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2024-02-20 | the detector could have seen this move; check the NSE closes on that date |
| MASFIN | 2024-02-22 | FMP_ONLY | — | SPLIT_OR_BONUS 3:1, factor 0.333333 on 2024-02-22 | the detector could have seen this move; check the NSE closes on that date |
| RPPL | 2024-02-26 | FMP_ONLY | — | SPLIT_OR_BONUS 3:1, factor 0.333333 on 2024-02-26 | the detector could have seen this move; check the NSE closes on that date |
| DRCSYSTEMS | 2024-02-27 | FMP_ONLY | — | SPLIT_OR_BONUS 3:1, factor 0.333333 on 2024-02-27 | the detector could have seen this move; check the NSE closes on that date |
| FIEMIND | 2024-02-28 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2024-02-28 | the detector could have seen this move; check the NSE closes on that date |
| CGCL | 2024-03-05 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2024-03-05 | the detector could have seen this move; check the NSE closes on that date |
| MANORAMA | 2024-03-07 | FMP_ONLY | — | SPLIT_OR_BONUS 5:1, factor 0.2 on 2024-03-07 | the detector could have seen this move; check the NSE closes on that date |
| BALKRISHNA | 2024-03-15 | FMP_ONLY | — | SPLIT_OR_BONUS 1453:1000, factor 0.688231 on 2024-03-15 | factor 0.6882 is not one of the detector's clean ratios |
| HCC | 2024-03-15 | FMP_ONLY | — | SPLIT_OR_BONUS 1041:1000, factor 0.960615 on 2024-03-15 | factor 0.9606 is between 0.75 and 1.35: below the detector's threshold |
| MKPL | 2024-03-15 | FMP_ONLY | — | SPLIT_OR_BONUS 3:1, factor 0.333333 on 2024-03-15 | the detector could have seen this move; check the NSE closes on that date |
| RAMASTEEL | 2024-03-19 | FMP_ONLY | — | SPLIT_OR_BONUS 3:1, factor 0.333333 on 2024-03-19 | the detector could have seen this move; check the NSE closes on that date |
| ADVANIHOTR | 2024-03-20 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2024-03-20 | the detector could have seen this move; check the NSE closes on that date |
| NRL | 2024-03-20 | FMP_ONLY | — | SPLIT_OR_BONUS 3:2, factor 0.666667 on 2024-03-20 | the detector could have seen this move; check the NSE closes on that date |
| JYOTISTRUC | 2024-03-21 | FMP_ONLY | — | SPLIT_OR_BONUS 1051:1000, factor 0.951475 on 2024-03-21 | factor 0.9515 is between 0.75 and 1.35: below the detector's threshold |
| REFEX | 2024-03-22 | FMP_ONLY | — | SPLIT_OR_BONUS 5:1, factor 0.2 on 2024-03-22 | the detector could have seen this move; check the NSE closes on that date |
| TIL | 2024-03-26 | FMP_ONLY | — | SPLIT_OR_BONUS 3619:1000, factor 0.276319 on 2024-03-26 | factor 0.2763 is not one of the detector's clean ratios |
| LAL | 2024-03-28 | FMP_ONLY | — | SPLIT_OR_BONUS 17:11, factor 0.647059 on 2024-03-28 | factor 0.6471 is not one of the detector's clean ratios |
| CUPID | 2024-04-04 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2024-04-04 | the detector could have seen this move; check the NSE closes on that date |
| SBGLP | 2024-04-18 | FMP_ONLY | — | SPLIT_OR_BONUS 10:1, factor 0.1 on 2024-04-18 | the detector could have seen this move; check the NSE closes on that date |
| IIFL | 2024-04-23 | FMP_ONLY | — | SPLIT_OR_BONUS 1029:1000, factor 0.971817 on 2024-04-23 | factor 0.9718 is between 0.75 and 1.35: below the detector's threshold |
| FMCGIETF | 2024-05-10 | LEDGER_ONLY | SPLIT_OR_BONUS price ratio 0.1 (HIGH) | — | no FMP share-count row for this instrument within 5 days |
| SONAMLTD | 2024-05-10 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2024-05-10 | the detector could have seen this move; check the NSE closes on that date |
| CANBK | 2024-05-15 | FMP_ONLY | — | SPLIT_OR_BONUS 5:1, factor 0.2 on 2024-05-15 | the detector could have seen this move; check the NSE closes on that date |
| KEEPLEARN | 2024-05-15 | FMP_ONLY | — | SPLIT_OR_BONUS 1581:1000, factor 0.632511 on 2024-05-15 | factor 0.6325 is not one of the detector's clean ratios |
| SOLARA | 2024-05-15 | FMP_ONLY | — | SPLIT_OR_BONUS 217:200, factor 0.921659 on 2024-05-15 | factor 0.9217 is between 0.75 and 1.35: below the detector's threshold |
| VARDMNPOLY | 2024-05-17 | FMP_ONLY | — | SPLIT_OR_BONUS 10:1, factor 0.1 on 2024-05-17 | the detector could have seen this move; check the NSE closes on that date |
| BDL | 2024-05-24 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2024-05-24 | the detector could have seen this move; check the NSE closes on that date |
| GMBREW | 2024-05-24 | FMP_ONLY | — | SPLIT_OR_BONUS 5:4, factor 0.8 on 2024-05-24 | factor 0.8 is between 0.75 and 1.35: below the detector's threshold |
| INOXWIND | 2024-05-24 | FMP_ONLY | — | SPLIT_OR_BONUS 4:1, factor 0.25 on 2024-05-24 | the detector could have seen this move; check the NSE closes on that date |
| SDBL | 2024-05-24 | FMP_ONLY | — | SPLIT_OR_BONUS 5:2, factor 0.4 on 2024-05-24 | factor 0.4 is not one of the detector's clean ratios |
| BALAXI | 2024-05-30 | FMP_ONLY | — | SPLIT_OR_BONUS 5:1, factor 0.2 on 2024-05-30 | the detector could have seen this move; check the NSE closes on that date |
| DAVANGERE | 2024-05-31 | FMP_ONLY | — | SPLIT_OR_BONUS 10:1, factor 0.1 on 2024-05-31 | the detector could have seen this move; check the NSE closes on that date |
| MOTILALOFS | 2024-06-10 | FMP_ONLY | — | SPLIT_OR_BONUS 4:1, factor 0.25 on 2024-06-10 | the detector could have seen this move; check the NSE closes on that date |
| KAMOPAINTS | 2024-06-14 | FMP_ONLY | — | SPLIT_OR_BONUS 5:1, factor 0.2 on 2024-06-14 | the detector could have seen this move; check the NSE closes on that date |
| KSHITIJPOL | 2024-06-18 | FMP_ONLY | — | SPLIT_OR_BONUS 1081:1000, factor 0.925069 on 2024-06-18 | factor 0.9251 is between 0.75 and 1.35: below the detector's threshold |
| SOBHA | 2024-06-19 | FMP_ONLY | — | SPLIT_OR_BONUS 1027:1000, factor 0.97371 on 2024-06-19 | factor 0.9737 is between 0.75 and 1.35: below the detector's threshold |
| PREMEXPLN | 2024-06-21 | FMP_ONLY | — | SPLIT_OR_BONUS 5:1, factor 0.2 on 2024-06-21 | the detector could have seen this move; check the NSE closes on that date |
| SEPC | 2024-06-25 | FMP_ONLY | — | SPLIT_OR_BONUS 1037:1000, factor 0.96432 on 2024-06-25 | factor 0.9643 is between 0.75 and 1.35: below the detector's threshold |
| AURIONPRO | 2024-06-27 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2024-06-27 | the detector could have seen this move; check the NSE closes on that date |
| AVONMORE | 2024-06-28 | FMP_ONLY | — | SPLIT_OR_BONUS 10:1, factor 0.1 on 2024-06-28 | the detector could have seen this move; check the NSE closes on that date |
| GPTINFRA | 2024-07-03 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2024-07-03 | the detector could have seen this move; check the NSE closes on that date |
| REMSONSIND | 2024-07-05 | FMP_ONLY | — | SPLIT_OR_BONUS 5:1, factor 0.2 on 2024-07-05 | the detector could have seen this move; check the NSE closes on that date |
| VERTOZ | 2024-07-05 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2024-07-05 | the detector could have seen this move; check the NSE closes on that date |
| GATECH | 2024-07-16 | FMP_ONLY | — | SPLIT_OR_BONUS 1159:1000, factor 0.862813 on 2024-07-16 | factor 0.8628 is between 0.75 and 1.35: below the detector's threshold |
| KPIGREEN | 2024-07-18 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2024-07-18 | the detector could have seen this move; check the NSE closes on that date |
| ALMONDZ | 2024-07-23 | FMP_ONLY | — | SPLIT_OR_BONUS 6:1, factor 0.166667 on 2024-07-23 | the detector could have seen this move; check the NSE closes on that date |
| AJMERA | 2024-08-02 | FMP_ONLY | — | SPLIT_OR_BONUS 51:50, factor 0.980392 on 2024-08-02 | factor 0.9804 is between 0.75 and 1.35: below the detector's threshold |
| AARTECH | 2024-08-09 | FMP_ONLY | — | SPLIT_OR_BONUS 3:2, factor 0.666667 on 2024-08-09 | the detector could have seen this move; check the NSE closes on that date |
| DJML | 2024-08-09 | FMP_ONLY | — | SPLIT_OR_BONUS 3:1, factor 0.333333 on 2024-08-09 | the detector could have seen this move; check the NSE closes on that date |
| RUSHIL | 2024-08-09 | FMP_ONLY | — | SPLIT_OR_BONUS 10:1, factor 0.1 on 2024-08-09 | the detector could have seen this move; check the NSE closes on that date |
| SAKUMA | 2024-08-09 | FMP_ONLY | — | SPLIT_OR_BONUS 5:1, factor 0.2 on 2024-08-09 | the detector could have seen this move; check the NSE closes on that date |
| GRPLTD | 2024-08-12 | FMP_ONLY | — | SPLIT_OR_BONUS 4:1, factor 0.25 on 2024-08-12 | the detector could have seen this move; check the NSE closes on that date |
| EIHAHOTELS | 2024-08-13 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2024-08-13 | the detector could have seen this move; check the NSE closes on that date |
| CDSL | 2024-08-23 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2024-08-23 | the detector could have seen this move; check the NSE closes on that date |
| VSTIND | 2024-09-06 | FMP_ONLY | — | SPLIT_OR_BONUS 11:1, factor 0.0909091 on 2024-09-06 | factor 0.09091 is not one of the detector's clean ratios |
| ANDHRAPAP | 2024-09-11 | FMP_ONLY | — | SPLIT_OR_BONUS 5:1, factor 0.2 on 2024-09-11 | the detector could have seen this move; check the NSE closes on that date |
| SGIL | 2024-09-11 | FMP_ONLY | — | SPLIT_OR_BONUS 128:125, factor 0.976562 on 2024-09-11 | factor 0.9766 is between 0.75 and 1.35: below the detector's threshold |
| BIGBLOC | 2024-09-12 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2024-09-12 | the detector could have seen this move; check the NSE closes on that date |
| VBL | 2024-09-12 | FMP_ONLY | — | SPLIT_OR_BONUS 5:2, factor 0.4 on 2024-09-12 | factor 0.4 is not one of the detector's clean ratios |
| MONARCH | 2024-09-13 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2024-09-13 | the detector could have seen this move; check the NSE closes on that date |
| SPORTKING | 2024-09-13 | FMP_ONLY | — | SPLIT_OR_BONUS 10:1, factor 0.1 on 2024-09-13 | the detector could have seen this move; check the NSE closes on that date |
| RPPL | 2024-09-17 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2024-09-17 | the detector could have seen this move; check the NSE closes on that date |
| NDL | 2024-09-19 | FMP_ONLY | — | SPLIT_OR_BONUS 10:1, factor 0.1 on 2024-09-19 | the detector could have seen this move; check the NSE closes on that date |
| SAKSOFT | 2024-09-19 | FMP_ONLY | — | SPLIT_OR_BONUS 5:4, factor 0.8 on 2024-09-19 | factor 0.8 is between 0.75 and 1.35: below the detector's threshold |
| AXITA | 2024-09-20 | FMP_ONLY | — | SPLIT_OR_BONUS 4:3, factor 0.75 on 2024-09-20 | factor 0.75 is not one of the detector's clean ratios |
| MINDTECK | 2024-09-20 | FMP_ONLY | — | SPLIT_OR_BONUS 5:4, factor 0.8 on 2024-09-20 | factor 0.8 is between 0.75 and 1.35: below the detector's threshold |
| PHOENIXLTD | 2024-09-20 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2024-09-20 | the detector could have seen this move; check the NSE closes on that date |
| RITES | 2024-09-20 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2024-09-20 | the detector could have seen this move; check the NSE closes on that date |
| UEL | 2024-09-20 | FMP_ONLY | — | SPLIT_OR_BONUS 5:4, factor 0.8 on 2024-09-20 | factor 0.8 is between 0.75 and 1.35: below the detector's threshold |
| SANGHVIMOV | 2024-09-27 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2024-09-27 | the detector could have seen this move; check the NSE closes on that date |
| NBCC | 2024-10-07 | FMP_ONLY | — | SPLIT_OR_BONUS 3:2, factor 0.666667 on 2024-10-07 | the detector could have seen this move; check the NSE closes on that date |
| HERCULES | 2024-10-11 | FMP_ONLY | — | SPLIT_OR_BONUS 289:125, factor 0.432526 on 2024-10-11 | factor 0.4325 is not one of the detector's clean ratios |
| VAISHALI | 2024-10-15 | FMP_ONLY | — | SPLIT_OR_BONUS 5:1, factor 0.2 on 2024-10-15 | the detector could have seen this move; check the NSE closes on that date |
| HEG | 2024-10-18 | FMP_ONLY | — | SPLIT_OR_BONUS 5:1, factor 0.2 on 2024-10-18 | the detector could have seen this move; check the NSE closes on that date |
| SUMEETINDS | 2024-10-18 | FMP_ONLY | — | CONSOLIDATION 1:20, factor 20 on 2024-10-18 | the detector could have seen this move; check the NSE closes on that date |
| SUKHJITS | 2024-10-25 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2024-10-25 | the detector could have seen this move; check the NSE closes on that date |
| PREMIERPOL | 2024-11-05 | FMP_ONLY | — | SPLIT_OR_BONUS 5:1, factor 0.2 on 2024-11-05 | the detector could have seen this move; check the NSE closes on that date |
| MOTISONS | 2024-11-08 | FMP_ONLY | — | SPLIT_OR_BONUS 10:1, factor 0.1 on 2024-11-08 | the detector could have seen this move; check the NSE closes on that date |
| ROTO | 2024-11-08 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2024-11-08 | the detector could have seen this move; check the NSE closes on that date |
| WEL | 2024-11-12 | LEDGER_ONLY | SPLIT_OR_BONUS price ratio 0.1 (HIGH) | — | no FMP share-count row for this instrument within 5 days |
| JTLIND | 2024-11-14 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2024-11-14 | the detector could have seen this move; check the NSE closes on that date |
| SHAKTIPUMP | 2024-11-25 | FMP_ONLY | — | SPLIT_OR_BONUS 6:1, factor 0.166667 on 2024-11-25 | the detector could have seen this move; check the NSE closes on that date |
| EASEMYTRIP | 2024-11-29 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2024-11-29 | the detector could have seen this move; check the NSE closes on that date |
| DIACABS | 2024-12-03 | FMP_ONLY | — | SPLIT_OR_BONUS 10:1, factor 0.1 on 2024-12-03 | the detector could have seen this move; check the NSE closes on that date |
| GLOBAL | 2024-12-10 | FMP_ONLY | — | SPLIT_OR_BONUS 5:2, factor 0.4 on 2024-12-10 | factor 0.4 is not one of the detector's clean ratios |
| SHRADHA | 2024-12-10 | FMP_ONLY | — | SPLIT_OR_BONUS 5:2, factor 0.4 on 2024-12-10 | factor 0.4 is not one of the detector's clean ratios |
| EXXARO | 2024-12-13 | FMP_ONLY | — | SPLIT_OR_BONUS 10:1, factor 0.1 on 2024-12-13 | the detector could have seen this move; check the NSE closes on that date |
| PCJEWELLER | 2024-12-16 | FMP_ONLY | — | SPLIT_OR_BONUS 10:1, factor 0.1 on 2024-12-16 | the detector could have seen this move; check the NSE closes on that date |
| SKYGOLD | 2024-12-16 | FMP_ONLY | — | SPLIT_OR_BONUS 10:1, factor 0.1 on 2024-12-16 | the detector could have seen this move; check the NSE closes on that date |
| LINC | 2024-12-20 | RATIO_MISMATCH | SPLIT_OR_BONUS price ratio 0.25 (HIGH) | SPLIT_OR_BONUS 2:1, factor 0.5 on 2024-12-20 | same ex-date, factors differ by more than 2.5% |
| MOKSH | 2024-12-20 | FMP_ONLY | — | SPLIT_OR_BONUS 1139:1000, factor 0.877963 on 2024-12-20 | factor 0.878 is between 0.75 and 1.35: below the detector's threshold |
| HARDWYN | 2024-12-27 | RATIO_MISMATCH | SPLIT_OR_BONUS price ratio 0.666667 (HIGH) | SPLIT_OR_BONUS 7:5, factor 0.714286 on 2024-12-27 | same ex-date, factors differ by more than 2.5% |
| NMDC | 2024-12-27 | FMP_ONLY | — | SPLIT_OR_BONUS 3:1, factor 0.333333 on 2024-12-27 | the detector could have seen this move; check the NSE closes on that date |
| BANCOINDIA | 2024-12-30 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2024-12-30 | the detector could have seen this move; check the NSE closes on that date |
| SURYAROSNI | 2025-01-01 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2025-01-01 | the detector could have seen this move; check the NSE closes on that date |
| KPIGREEN | 2025-01-03 | FMP_ONLY | — | SPLIT_OR_BONUS 3:2, factor 0.666667 on 2025-01-03 | the detector could have seen this move; check the NSE closes on that date |
| JAGSNPHARM | 2025-01-08 | FMP_ONLY | — | SPLIT_OR_BONUS 5:2, factor 0.4 on 2025-01-08 | factor 0.4 is not one of the detector's clean ratios |
| CALSOFT | 2025-01-15 | FMP_ONLY | — | SPLIT_OR_BONUS 171:100, factor 0.584795 on 2025-01-15 | factor 0.5848 is not one of the detector's clean ratios |
| KITEX | 2025-01-17 | FMP_ONLY | — | SPLIT_OR_BONUS 3:1, factor 0.333333 on 2025-01-17 | the detector could have seen this move; check the NSE closes on that date |
| MAZDA | 2025-01-28 | FMP_ONLY | — | SPLIT_OR_BONUS 5:1, factor 0.2 on 2025-01-28 | the detector could have seen this move; check the NSE closes on that date |
| BURNPUR | 2025-01-30 | FMP_ONLY | — | CONSOLIDATION 1:5, factor 5 on 2025-01-30 | the detector could have seen this move; check the NSE closes on that date |
| JBMA | 2025-01-31 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2025-01-31 | the detector could have seen this move; check the NSE closes on that date |
| REDTAPE | 2025-02-04 | FMP_ONLY | — | SPLIT_OR_BONUS 4:1, factor 0.25 on 2025-02-04 | the detector could have seen this move; check the NSE closes on that date |
| KSOLVES | 2025-02-06 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2025-02-06 | the detector could have seen this move; check the NSE closes on that date |
| AGIIL | 2025-02-07 | LEDGER_ONLY | SPLIT_OR_BONUS price ratio 0.5 (HIGH) | — | no FMP share-count row for this instrument within 5 days |
| RAMAPHO | 2025-02-07 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2025-02-07 | the detector could have seen this move; check the NSE closes on that date |
| EFCIL | 2025-02-11 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2025-02-11 | the detector could have seen this move; check the NSE closes on that date |
| TTL | 2025-02-12 | FMP_ONLY | — | SPLIT_OR_BONUS 10:1, factor 0.1 on 2025-02-12 | the detector could have seen this move; check the NSE closes on that date |
| TARIL | 2025-02-14 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2025-02-14 | the detector could have seen this move; check the NSE closes on that date |
| KOTHARIPRO | 2025-02-18 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2025-02-18 | the detector could have seen this move; check the NSE closes on that date |
| JINDWORLD | 2025-02-28 | FMP_ONLY | — | SPLIT_OR_BONUS 5:1, factor 0.2 on 2025-02-28 | the detector could have seen this move; check the NSE closes on that date |
| COASTCORP | 2025-03-04 | FMP_ONLY | — | SPLIT_OR_BONUS 5:1, factor 0.2 on 2025-03-04 | the detector could have seen this move; check the NSE closes on that date |
| MGEL | 2025-03-04 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2025-03-04 | the detector could have seen this move; check the NSE closes on that date |
| ANANDRATHI | 2025-03-05 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2025-03-05 | the detector could have seen this move; check the NSE closes on that date |
| IOLCP | 2025-03-11 | FMP_ONLY | — | SPLIT_OR_BONUS 5:1, factor 0.2 on 2025-03-11 | the detector could have seen this move; check the NSE closes on that date |
| GREENLAM | 2025-03-21 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2025-03-21 | the detector could have seen this move; check the NSE closes on that date |
| ACUTAAS | 2025-04-25 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2025-04-25 | the detector could have seen this move; check the NSE closes on that date |
| BASML | 2025-04-30 | FMP_ONLY | — | SPLIT_OR_BONUS 261:250, factor 0.957854 on 2025-04-30 | factor 0.9579 is between 0.75 and 1.35: below the detector's threshold |
| UNITEDPOLY | 2025-05-02 | FMP_ONLY | — | SPLIT_OR_BONUS 10:1, factor 0.1 on 2025-05-02 | the detector could have seen this move; check the NSE closes on that date |
| ABFRL | 2025-05-22 | LEDGER_ONLY | SPLIT_OR_BONUS price ratio 0.333333 (HIGH) | — | no FMP share-count row for this instrument within 5 days |
| VESUVIUS | 2025-06-10 | FMP_ONLY | — | SPLIT_OR_BONUS 10:1, factor 0.1 on 2025-06-10 | the detector could have seen this move; check the NSE closes on that date |
| VIMTALABS | 2025-06-13 | LEDGER_ONLY | SPLIT_OR_BONUS price ratio 0.5 (HIGH) | — | no FMP share-count row for this instrument within 5 days |
| BAJFINANCE | 2025-06-16 | RATIO_MISMATCH | SPLIT_OR_BONUS price ratio 0.1 (HIGH) | SPLIT_OR_BONUS 2:1, factor 0.5 on 2025-06-16 | same ex-date, factors differ by more than 2.5% |
| VERTOZ | 2025-06-25 | FMP_ONLY | — | CONSOLIDATION 1:10, factor 10 on 2025-06-25 | the detector could have seen this move; check the NSE closes on that date |
| CCAVENUE | 2025-06-26 | FMP_ONLY | — | SPLIT_OR_BONUS 559:500, factor 0.894454 on 2025-06-26 | factor 0.8945 is between 0.75 and 1.35: below the detector's threshold |
| CONCOR | 2025-07-04 | FMP_ONLY | — | SPLIT_OR_BONUS 5:4, factor 0.8 on 2025-07-04 | factor 0.8 is between 0.75 and 1.35: below the detector's threshold |
| IRISDOREME | 2025-07-04 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2025-07-04 | the detector could have seen this move; check the NSE closes on that date |
| PARAS | 2025-07-04 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2025-07-04 | the detector could have seen this move; check the NSE closes on that date |
| TTL | 2025-07-04 | FMP_ONLY | — | SPLIT_OR_BONUS 513:500, factor 0.974659 on 2025-07-04 | factor 0.9747 is between 0.75 and 1.35: below the detector's threshold |
| ROTO | 2025-07-11 | FMP_ONLY | — | SPLIT_OR_BONUS 3:1, factor 0.333333 on 2025-07-11 | the detector could have seen this move; check the NSE closes on that date |
| ANUHPHR | 2025-07-15 | LEDGER_ONLY | SPLIT_OR_BONUS price ratio 0.5 (HIGH) | — | no FMP share-count row for this instrument within 5 days |
| KILITCH | 2025-07-15 | FMP_ONLY | — | SPLIT_OR_BONUS 1021:1000, factor 0.979432 on 2025-07-15 | factor 0.9794 is between 0.75 and 1.35: below the detector's threshold |
| INDOTHAI | 2025-07-18 | FMP_ONLY | — | SPLIT_OR_BONUS 10:1, factor 0.1 on 2025-07-18 | the detector could have seen this move; check the NSE closes on that date |
| JTEKTINDIA | 2025-07-25 | FMP_ONLY | — | SPLIT_OR_BONUS 511:500, factor 0.978474 on 2025-07-25 | factor 0.9785 is between 0.75 and 1.35: below the detector's threshold |
| KELLTONTEC | 2025-07-25 | FMP_ONLY | — | SPLIT_OR_BONUS 5:1, factor 0.2 on 2025-07-25 | the detector could have seen this move; check the NSE closes on that date |
| INOXWIND | 2025-07-29 | FMP_ONLY | — | SPLIT_OR_BONUS 507:500, factor 0.986193 on 2025-07-29 | factor 0.9862 is between 0.75 and 1.35: below the detector's threshold |
| INDIAGLYCO | 2025-08-12 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2025-08-12 | the detector could have seen this move; check the NSE closes on that date |
| DEVIT | 2025-08-21 | FMP_ONLY | — | SPLIT_OR_BONUS 5:2, factor 0.4 on 2025-08-21 | factor 0.4 is not one of the detector's clean ratios |
| AARON | 2025-08-25 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2025-08-25 | the detector could have seen this move; check the NSE closes on that date |
| KARURVYSYA | 2025-08-26 | FMP_ONLY | — | SPLIT_OR_BONUS 6:5, factor 0.833333 on 2025-08-26 | factor 0.8333 is between 0.75 and 1.35: below the detector's threshold |
| STEELCAS | 2025-08-29 | FMP_ONLY | — | SPLIT_OR_BONUS 5:1, factor 0.2 on 2025-08-29 | the detector could have seen this move; check the NSE closes on that date |
| PAVNAIND | 2025-09-01 | FMP_ONLY | — | SPLIT_OR_BONUS 10:1, factor 0.1 on 2025-09-01 | the detector could have seen this move; check the NSE closes on that date |
| FISCHER | 2025-09-12 | LEDGER_ONLY | SPLIT_OR_BONUS price ratio 0.1 (HIGH) | — | no FMP share-count row for this instrument within 5 days |
| GODFRYPHLP | 2025-09-16 | FMP_ONLY | — | SPLIT_OR_BONUS 3:1, factor 0.333333 on 2025-09-16 | the detector could have seen this move; check the NSE closes on that date |
| ADANIPOWER | 2025-09-22 | FMP_ONLY | — | SPLIT_OR_BONUS 5:1, factor 0.2 on 2025-09-22 | the detector could have seen this move; check the NSE closes on that date |
| TIMETECHNO | 2025-09-23 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2025-09-23 | the detector could have seen this move; check the NSE closes on that date |
| NAZARA | 2025-09-26 | RATIO_MISMATCH | SPLIT_OR_BONUS price ratio 0.25 (MEDIUM) | SPLIT_OR_BONUS 2:1, factor 0.5 on 2025-09-26 | same ex-date, factors differ by more than 2.5% |
| SUMEETINDS | 2025-10-03 | FMP_ONLY | — | SPLIT_OR_BONUS 5:1, factor 0.2 on 2025-10-03 | the detector could have seen this move; check the NSE closes on that date |
| SIGMA | 2025-10-06 | FMP_ONLY | — | SPLIT_OR_BONUS 10:1, factor 0.1 on 2025-10-06 | the detector could have seen this move; check the NSE closes on that date |
| UNIVASTU | 2025-10-13 | LEDGER_ONLY | SPLIT_OR_BONUS price ratio 0.333333 (HIGH) | — | no FMP share-count row for this instrument within 5 days |
| ABINFRA | 2025-10-17 | LEDGER_ONLY | SPLIT_OR_BONUS price ratio 0.1 (HIGH) | — | no FMP share-count row for this instrument within 5 days |
| VIVIANA | 2025-11-19 | FMP_ONLY | — | SPLIT_OR_BONUS 8:5, factor 0.625 on 2025-11-19 | factor 0.625 is not one of the detector's clean ratios |
| HDFCAMC | 2025-11-26 | LEDGER_ONLY | SPLIT_OR_BONUS price ratio 0.5 (MEDIUM) | — | no FMP share-count row for this instrument within 5 days |
| SIKKO | 2025-11-27 | FMP_ONLY | — | SPLIT_OR_BONUS 10:1, factor 0.1 on 2025-11-27 | the detector could have seen this move; check the NSE closes on that date |
| SIKKO | 2025-12-08 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2025-12-08 | the detector could have seen this move; check the NSE closes on that date |
| BECTORFOOD | 2025-12-12 | FMP_ONLY | — | SPLIT_OR_BONUS 5:1, factor 0.2 on 2025-12-12 | the detector could have seen this move; check the NSE closes on that date |
| BHARATRAS | 2025-12-12 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2025-12-12 | the detector could have seen this move; check the NSE closes on that date |
| MONEYBOXX | 2025-12-15 | LEDGER_ONLY | SPLIT_OR_BONUS price ratio 0.5 (HIGH) | — | no FMP share-count row for this instrument within 5 days |
| ORIENTTECH | 2026-01-05 | FMP_ONLY | — | SPLIT_OR_BONUS 11:10, factor 0.909091 on 2026-01-05 | factor 0.9091 is between 0.75 and 1.35: below the detector's threshold |
| SKMEGGPROD | 2026-01-12 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2026-01-12 | the detector could have seen this move; check the NSE closes on that date |
| AIIL | 2026-01-13 | FMP_ONLY | — | SPLIT_OR_BONUS 5:1, factor 0.2 on 2026-01-13 | the detector could have seen this move; check the NSE closes on that date |
| AJMERA | 2026-01-14 | DATE_MISMATCH | SPLIT_OR_BONUS price ratio 0.2 (HIGH) | SPLIT_OR_BONUS 5:1, factor 0.2 on 2026-01-15 | FMP's date is +1 calendar day(s) from the ledger's |
| BESTAGRO | 2026-01-16 | FMP_ONLY | — | SPLIT_OR_BONUS 15:1, factor 0.0666667 on 2026-01-16 | factor 0.06667 is not one of the detector's clean ratios |
| AXITA | 2026-02-13 | FMP_ONLY | — | SPLIT_OR_BONUS 11:10, factor 0.909091 on 2026-02-13 | factor 0.9091 is between 0.75 and 1.35: below the detector's threshold |
| DELPHIFX | 2026-02-13 | FMP_ONLY | — | SPLIT_OR_BONUS 3:1, factor 0.333333 on 2026-02-13 | the detector could have seen this move; check the NSE closes on that date |
| AQYLON | 2026-03-05 | FMP_ONLY | — | SPLIT_OR_BONUS 10:1, factor 0.1 on 2026-03-05 | the detector could have seen this move; check the NSE closes on that date |
| SILVERTUC | 2026-03-06 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2026-03-06 | the detector could have seen this move; check the NSE closes on that date |
| CUPID | 2026-03-09 | FMP_ONLY | — | SPLIT_OR_BONUS 5:1, factor 0.2 on 2026-03-09 | the detector could have seen this move; check the NSE closes on that date |
| METROPOLIS | 2026-03-20 | FMP_ONLY | — | SPLIT_OR_BONUS 4:1, factor 0.25 on 2026-03-20 | the detector could have seen this move; check the NSE closes on that date |
| KILITCH | 2026-03-24 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2026-03-24 | the detector could have seen this move; check the NSE closes on that date |
| HIRECT | 2026-03-27 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2026-03-27 | the detector could have seen this move; check the NSE closes on that date |
| IRB | 2026-03-30 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2026-03-30 | the detector could have seen this move; check the NSE closes on that date |
| RNBDENIMS | 2026-04-02 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2026-04-02 | the detector could have seen this move; check the NSE closes on that date |
| GRAUWEIL | 2026-04-20 | FMP_ONLY | — | SPLIT_OR_BONUS 2:1, factor 0.5 on 2026-04-20 | the detector could have seen this move; check the NSE closes on that date |
| AVROIND | 2026-05-05 | FMP_ONLY | — | SPLIT_OR_BONUS 10:1, factor 0.1 on 2026-05-05 | the detector could have seen this move; check the NSE closes on that date |
| LEMERITE | 2026-05-29 | FMP_ONLY | — | SPLIT_OR_BONUS 5:1, factor 0.2 on 2026-05-29 | the detector could have seen this move; check the NSE closes on that date |
| E2E | 2026-06-05 | FMP_ONLY | — | SPLIT_OR_BONUS 10:1, factor 0.1 on 2026-06-05 | the detector could have seen this move; check the NSE closes on that date |
| CUB | 2026-06-12 | FMP_ONLY | — | SPLIT_OR_BONUS 4:3, factor 0.75 on 2026-06-12 | factor 0.75 is not one of the detector's clean ratios |
| BRIGADE | 2026-06-17 | FMP_ONLY | — | SPLIT_OR_BONUS 4:3, factor 0.75 on 2026-06-17 | factor 0.75 is not one of the detector's clean ratios |
| KOTYARK | 2026-06-24 | FMP_ONLY | — | SPLIT_OR_BONUS 11:1, factor 0.0909091 on 2026-06-24 | factor 0.09091 is not one of the detector's clean ratios |
| GOLDIAM | 2026-07-10 | FMP_ONLY | — | SPLIT_OR_BONUS 4:3, factor 0.75 on 2026-07-10 | factor 0.75 is not one of the detector's clean ratios |
| HARDWYN | 2026-07-28 | FMP_ONLY | — | SPLIT_OR_BONUS 7:5, factor 0.714286 on 2026-07-28 | factor 0.7143 is not one of the detector's clean ratios |
| SABEVENTS | 2026-08-05 | FMP_ONLY | — | CONSOLIDATION 1:20, factor 20 on 2026-08-05 | the detector could have seen this move; check the NSE closes on that date |
| KSE | 2026-08-17 | FMP_ONLY | — | SPLIT_OR_BONUS 10:1, factor 0.1 on 2026-08-17 | the detector could have seen this move; check the NSE closes on that date |
| DUCON | 2026-08-25 | FMP_ONLY | — | SPLIT_OR_BONUS 707:500, factor 0.707214 on 2026-08-25 | factor 0.7072 is not one of the detector's clean ratios |

## Reviewer notes

Written after the results were seen. They explain disagreements; they do not change the gate or the verdict.

**The verdict stands: FAIL, 130 of 148 HIGH events matched (87.8%) against 90%.** The 18 unmatched
HIGH events, grouped. Items marked *inference* were not checked against NSE announcements.

| Group | Events (HIGH) | Reading |
|---|---|---|
| Ledger event is probably not a share-count action (*inference*) | ZEEL 2024-01-23 (0.667; the day after the Sony merger was called off), ABFRL 2025-05-22 (0.333; demerger of Aditya Birla Lifestyle Brands), M&MFIN 2020-07-22 (0.667; possibly its 2020 rights issue) | A detector false positive is not a gap in FMP |
| FMP has one of two same-day actions (*inference from the ratios*) | 360ONE 2023-03-02, LINC 2024-12-20 (ledger 0.25, FMP 2:1 only), BAJFINANCE 2025-06-16 (ledger 0.1, FMP 2:1 only; the extra 0.2 fits its 4:1 bonus); also NAZARA 2025-09-26 (MEDIUM) | FMP is incomplete for combined split + bonus days |
| FMP's exact terms vs the detector's snapped ratio | BASML 2021-09-08 (FMP 31:20 = 0.645, ledger 0.667), HARDWYN 2024-12-27 (FMP 7:5 = 0.714, ledger 0.667) | Same event; the detector rounds to its clean list, FMP gives non-standard terms |
| One day apart | AJMERA (ledger 2026-01-14, FMP 2026-01-15) | Date disagreement |
| An ETF | FMCGIETF 2024-05-10 (0.1) | FMP's splits list has nothing for it |
| No FMP row, not explained | WEL 2024-11-12, AGIIL 2025-02-07, VIMTALABS 2025-06-13, ANUHPHR 2025-07-15, FISCHER 2025-09-12, UNIVASTU 2025-10-13, ABINFRA 2025-10-17, MONEYBOXX 2025-12-15 | Mostly small caps in 2025; FMP may be late or missing them |

Sensitivity, for information only: without the three probable non-share-count events the rate is
130 of 145 = 89.7%, still below the threshold.

**The bigger finding is in the other direction.** FMP lists 566 share-count rows in the window for
instruments in our NSE lake that the ledger does not have; for 360 of them the factor is one the
detector can see. Four were checked against `lake_v2/nse-cal-v1` closes (read-only):

| Symbol | FMP | NSE closes in our lake | Why the detector missed it |
|---|---|---|---|
| TATASTEEL | 2022-07-28, 10:1 | 959.40 → 100.35 (ratio 0.1046) | 4.6% from 0.1, outside the 2.5% snap tolerance |
| IRCTC | 2021-10-28, 5:1 | 4,130.15 → 913.50 (0.2212) | 10.6% from 0.2 |
| CANBK | 2024-05-15, 5:1 | 566.55 → 119.00 (0.2100) | 5.0% from 0.2 |
| HDFCBANK | 2019-09-19, 2:1 | the 2019 file has 61 rows from 2019-08-23, none in September | The event falls in a gap in our lake, so there is no one-day ratio |

So `nse-ca-v1` misses real splits whenever the stock also moved on the ex-date, or the lake has a
gap there. Research tools that use the ledger to leave out metrics spanning an event do not leave
them out for these events. Whether to build a ledger v2 (for example from FMP plus the detector, or
with a looser snap tolerance) is a human decision; nothing here changes the ledger.

Also in the FMP-only list: factors such as 100, 1000, 666.7 and 30 (very large consolidations).
These look like FMP errors or face-value changes and were not checked.
