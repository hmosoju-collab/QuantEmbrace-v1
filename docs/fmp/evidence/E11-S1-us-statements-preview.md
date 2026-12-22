# E11-S1 — US statements preview (with the as-reported check) and the E11-S2 loader on real data

Status: built 2026-12-22, awaiting review. Nothing was promoted; no lake file was written. Previews went to the scratchpad (`/private/tmp/claude-501/s/729070871092/scratchpad/agent-fundamentals/`).

Code: `services/backtesting/providers/fmp/curators_fundamentals.py`, `services/backtesting/pit.py`, `services/backtesting/fundamentals_loader.py`, `scripts/backtest/compare_fundamentals_pulls.py`. Tests: `tests/backtest/test_fmp_fundamentals_curators.py` (12), `test_pit.py` (24), `test_fundamentals_loader.py` (22).

## 1. Ingests used

| Dataset | Ingest (`backtest-data/quarantine/fmp/…`) | Gate | Responses |
|---|---|---|---|
| `income_statement` | `dataset=income_statement/ingest_date=2026-12-22` | PASS, 2 warnings | 3,306 (1,653 symbols × annual, quarter); 1,142 empty |
| `balance_sheet_statement` | same date | PASS, 2 warnings | 3,306 |
| `cash_flow_statement` | same date | PASS, 2 warnings | 3,306 |
| `financial_statement_full_as_reported` | same date | PASS, 1 warning | 1,653 (annual); 661 empty |

## 2. Curation results

Two runs per dataset: with the real instrument master (build `b282c18839900634`), and with every FMP symbol standing for itself, to describe the whole ingest.

| Dataset | Rows | Annual | Quarter | FILED | ESTIMATED | FIRST_SEEN | Symbols with data | Peak RSS | Time |
|---|---|---|---|---|---|---|---|---|---|
| income | 144,627 | 29,538 | 115,089 | 113,617 (78.6%) | 31,000 | 10 | 1,084 | 504 MB | 20 s |
| balance | 137,393 | 28,936 | 108,457 | 113,491 (82.6%) | 23,891 | 11 | 1,084 | 557 MB | 31 s |
| cash flow | 134,845 | 27,819 | 107,026 | 113,272 (84.0%) | 21,563 | 10 | 1,081 | 507 MB | 27 s |

- No row was unusable, duplicated or in conflict. Median filing lag (FILED rows): 40 days.
- Currencies: 98.2% USD; the rest CAD, MXN, CNY, EUR, GBP… (foreign filers), stored as reported, never converted.
- The 10–11 FIRST_SEEN rows are recent periods of funds and foreign filers whose filing date equals the period end (FT, PDI, AMX, ASR, …), first seen inside the window.
- Peak memory through the promote path (`FmpAdapter.curate` → `write_curated`, which holds the curated rows and a checked copy): **614 MB** for income, 21 s. Acceptable on this machine; promote holds every row of an ingest twice, so a streaming write per file would halve it (a change to `providers/promote.py`, not made here).

### Resolution against the instrument master

With build `b282c18839900634`, **75 symbols resolve; 1,009 symbols with data do not** (same set for all three statements). Stored rows: income 13,600, balance 12,888, cash flow 12,516. The master has 97 US symbols today (the lake's US universe); extending it is another story. Unresolved rows are counted, never stored. List: `E11-S1-unresolved-us-symbols.txt`.

### Symbols with no statements at all

569 of the 1,653 requested symbols (34%) returned no statement of any kind: ACE, AET, ANDV, APCC, … — old tickers of companies that were acquired or delisted. FMP's statement endpoints do not serve most dead US companies under their historical tickers. This matters for E15-S3 (survivorship): a delisted-inclusive universe will lack fundamentals for about a third of its names unless another identifier works.

### FILED share by period-end year

| Period end | Income rows | FILED | Balance FILED | Cash-flow FILED |
|---|---|---|---|---|
| 1983–1989 | 7,995 | 0.2% | 0.1% | 0.3% |
| 1990–1992 | 6,269 | 0.4% | 0.4% | 0.3% |
| 1993–1994 | 4,798 | 36.6% | 39.2% | 39.0% |
| 1995–1999 | 14,116 | 78.2% | 80.2% | 80.0% |
| 2000–2004 | 16,902 | 85.8% | 87.0% | 87.3% |
| 2005–2009 | 19,368 | 88.6% | 89.7% | 89.6% |
| 2010–2014 | 21,735 | 89.7% | 90.3% | 89.8% |
| 2015–2019 | 23,348 | 90.8% | 91.3% | 91.1% |
| 2020–2022 | 13,857 | 93.1% | 93.6% | 93.4% |
| 2023–2024 | 9,004 | 94.4% | 94.5% | 94.4% |
| 2025–2026 | 7,235 | 97.1% | 97.1% | 97.3% |

FILED begins with EDGAR (1993). Before that the filing date equals the period end and every row is ESTIMATED. After 1995 the remaining 6–20% are mostly closed-end funds and foreign private issuers (CP, AMX, SA, BGT, EVT, PCLB…) where FMP gives the period end as filing date, plus 35 recent rows whose filing date is before the period end (52/53-week fiscal years: MRVL, ASO).

## 3. The loader on the real build (E11-S2)

- Reading all 144,627 income rows (2,164 files) through the loader, numbering versions and checking every row: 7.5 s, 176 MB peak. The build was verified once.
- **No row has `available_at` on or before its period end** (0 of 144,627; same for the Indian builds).
- Spot check, AAPL quarter ended 2019-12-28: FMP filing date 2020-01-29, accepted "2020-01-28 18:02:44" (stored as 23:02 UTC on the unconfirmed Eastern assumption). As of 2020-01-29 the loader returns the previous quarter; from 2020-01-30 14:30 UTC it returns this one, FILED. Apple published the results after the close on 28 January, so the rule is about a day and a half conservative here.
- Without an opt-in, the same AAPL query raises `IneligibleData` because AAPL's 1985–1992 rows are ESTIMATED and visible at that date. A study must choose `OptIn(qualities={"ESTIMATED"}, …)` or `OptIn(skip_ineligible=True, …)`; both are recorded in `provenance()`.

## 4. As-reported (decision and findings)

Decision: **no curated as-reported table.** FMP's `financial-statement-full-as-reported` returns XBRL tags flattened to one value per tag, with no filing date and no context. Storing it would add a second, unordered copy of the same facts. Instead, `curators_fundamentals.compare_as_reported` checks the standard statements against it on the core items (CLI: `compare_fundamentals_pulls.py as-reported`).

Run over the full ingests (107 s, 595 MB peak): 11,487 (symbol, fiscal year) annual pairs; 18,178 standard annual rows have no as-reported counterpart (before 2009, or a symbol with no as-reported data); 230 as-reported records have no standard row.

| Item | Agree (±0.5%) | Differ | Split-adjusted | Missing tag |
|---|---|---|---|---|
| net_income | 80.5% | 19.5% | — | 187 |
| operating_cash_flow | 82.4% | 17.6% | — | 234 |
| eps_diluted | 77.5% | 16.1% | 704 rows | 518 |
| total_assets | 69.1% | 30.9% | — | 45 |
| shareholders_equity | 68.6% | 31.4% | — | 976 |
| gross_profit | 67.6% | 32.4% | — | 6,711 |
| operating_income | 54.2% | 45.8% | — | 2,589 |
| revenue | 39.2% | 60.8% | — | 877 |

What the disagreements are:

1. **Real restatements exist and the check finds them.** AAPL FY2009: every item differs (revenue 36.5 B as reported against 42.6 B in FMP's standard statement) — Apple's retrospective adoption of the 2009 revenue-recognition rules. AAPL FY2016–2017 operating cash flow (an accounting-standard reclassification). FMP's standard statements show the restated values with the original filing date, so a backtest that trusts the standard statement uses numbers that were not public on that date. Our own revision capture (E15-S2) cannot see restatements that happened before our first pull.
2. **Per-share values are split-adjusted in the standard statements.** 704 EPS rows differ from the as-reported value by a whole-number ratio (AAPL FY2019 2.97 against 11.89 = the 2020 4:1 split; FY2013 1.42 against 39.75 = 7:1 × 4:1). A per-share value from the standard statement on a past date embeds splits that had not happened yet. It is only consistent with prices adjusted to today; a study using unadjusted prices must undo the splits (corporate-actions table, E12-S2).
3. **Definitions differ.** Bank revenue (JPM: FMP's 279.7 B is gross; the 10-K's "revenues net of interest expense" is 182.4 B); net income to common against total net income (JPM 2009–2012, preferred dividends).
4. **FMP's flattening is not reliable for item checks.** `assets` for AA is 12.3 B against 14.6 B consolidated, and −271 M in FY2018; AAL 68.8 B against 61.8 B. These are values from another XBRL context (a segment or a parent-only figure) kept under the same tag. Only 19 of the 3,540 total-asset differences equal the prior year's value, so it is not a period shift. The flattening loses the context that would tell them apart.

Consequence: the agreement share is a lower bound on how often FMP's standard statements still match what was filed, and a disagreement is not by itself a restatement. Agreement by period-end year: 2009 81%, 2012 57%, 2015 58%, 2018 56%, 2021 73%, 2024 79%, 2025 84% (all items pooled). A reliable original-versus-restated measure needs filing-level data with contexts and filing dates (SEC EDGAR company facts carry both); that is outside this story.

## 5. Revision capture and the re-pull comparison (E15-S2)

- Every curated row carries `values_hash` (`vh1:` + SHA-256; rules in `E15-S1-available-at-rules.md` §6), `revision` 0 and `first_seen_at` = the ingest's retrieval time.
- `scripts/backtest/compare_fundamentals_pulls.py builds A B` (promoted builds) or `ingests --dataset D A B` (straight from quarantine, by FMP symbol, nothing written) gives, per period: UNCHANGED, VALUES_CHANGED (with the fields), FIELDS_ONLY (FMP's field set changed), METADATA_ONLY (filing date or currency), ONLY_A, ONLY_B, by period-end year. This is what the 2027-01-20 re-pull (doc 11 §5 step 5, §8 last criterion) will use; it has not been run because there is no second pull yet.

## 6. Open questions

1. Whether `IneligibleData` by default is the right ergonomics for US studies (any study touching pre-1993 history must opt in or skip).
2. Whether to de-adjust per-share items for splits at read time (needs the corporate-actions table).
3. Whether to source original US values from SEC EDGAR, given finding 4.
4. Streaming writes in `promote` (614 MB now; would matter if the US universe grows several-fold).
