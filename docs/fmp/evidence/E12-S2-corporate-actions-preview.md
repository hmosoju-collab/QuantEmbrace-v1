# E12-S2 — US corporate actions and earnings dates: curated preview

Date: 2026-12-22. Status: **built; preview only, nothing promoted.** No FMP call was made for this
work; it reads the ingests the orchestrator fetched on 2026-12-22. Nothing was written under a lake
root, the registry or `governance/corporate_actions/`.

| Item | Value |
|---|---|
| Ingests | `quarantine/fmp/dataset={splits,dividends,earnings}/ingest_date=2026-12-22`, each over `docs/fmp/evidence/universes/us_universe.txt` (1,653 symbols); gate reports PASS (1 warning each: plan accuracy outside the 1.5x band) |
| Curators | `services/backtesting/providers/fmp/curators_actions.py`, version `1+instruments=b282c18839900634` |
| Tables | `lake/reference/corporate_actions/dataset=<splits|dividends>/build=…/market=US/part-0.parquet` (schema 2) and `lake/reference/earnings_events/dataset=earnings/build=…/market=US/part-0.parquet` (schema 1) |
| Instrument master used | build `b282c18839900634` (the E12-S1 enriched build). **Only the 97 symbols of our US lake resolve in it**, so every other US symbol is counted as unresolved below. The counts of stored rows grow when the extended master lands; the mapping does not change |
| Preview output | `FmpAdapter(curators=curators_actions.curators(resolver)).curate(...)` into the session scratch area, not the lake |

## ADR-054 — corporate-actions key (decision taken by the orchestrator; text for the ADR)

**Context.** E08-S2 keyed `reference/corporate_actions` on (`instrument_id`, `action_type`, `ex_date`)
and left open that two distinct actions of one type on one ex-date (a regular and an extra dividend
the provider does not mark as special, or two histories merged under one ticker) would collide.

**Decision.** `CORPORATE_ACTIONS` goes to `schema_version = 2` with a new required column
`action_seq` (int64, >= 0). Key = (`instrument_id`, `action_type`, `ex_date`, `action_seq`).
Provider rows whose mapped fields are all equal collapse to one row and are counted. Distinct rows of
one type on one ex-date get `action_seq` 0, 1, … in a deterministic order: `cash_amount`,
`record_date`, `payment_date`, `announcement_date`, `raw_ref` (empty values first). The curator also
puts `ratio_numerator`, `ratio_denominator` after `cash_amount`; both are empty for dividends, so for
dividends the order is exactly the one above. No build of version 1 was ever written, so version 2
is the first version on disk.

**Consequences.** A reader that adjusts prices must apply every row of an ex-date, not one. A row
with `action_seq > 0` is a signal worth reading: in this preview there are none after the
special-dividend mapping (below); before it there were 16, all a regular plus a special dividend.

## Mapping decisions (beyond the brief)

1. **FMP `splitType` decides what a split row is.** The `splits` list is not only splits:
   2,783 `stock-split`, 42 `spin-off`, 31 `stock-dividend`, 1 `rights-issue`, 1 empty.
   - `stock-split`: SPLIT (numerator > denominator) or CONSOLIDATION (numerator < denominator).
   - `stock-dividend` with numerator > denominator: BONUS (e.g. DIS 51:50 in the 1970s). With
     numerator < denominator the label contradicts the terms (AIV 2020-12-01 807:1000, JCI
     2016-09-06 191:200, VTR 2015-08-18 — spin-offs and merger reclassifications): **not stored**, counted.
   - `spin-off`: DEMERGER with ratio empty and `price_factor` = denominator / numerator. FMP's
     terms here are a price-adjustment factor, not a share ratio (GE 2023-01-04 is 1281:1000,
     factor 0.7806 for the GE HealthCare spin-off).
   - `rights-issue`: RIGHTS, `price_factor` only (CRF 2022-04-14, not in our lake).
   - empty `splitType` (CHTR 2016-05-18 4521:5000, the Time Warner Cable merger): not stored, counted.
2. **SPECIAL_DIVIDEND only when FMP's `frequency` is exactly `Special`** (914 raw rows). This is
   FMP's own label and is kept as a single-source claim. It is not always right: AT&T's 2003 rows of
   $0.05 and $0.10 carry it. `Irregular` (439 rows) stays CASH_DIVIDEND. Nothing is inferred from the
   amount or the yield.
3. **`cash_amount` is FMP's `dividend`, not `adjDividend`.** They differ in 34,549 of 85,735 raw
   rows. `adjDividend` is restated for later splits and spin-offs: AAPL 2020-08-07 is 0.82 declared,
   0.205 adjusted (the 4:1 split of 2020-08-31); A 2014-09-26 is 0.132 declared, 0.0944 adjusted
   (the Keysight spin-off). The declared amount is the one a holder received on the ex-date.
4. **Currency is the market's** (USD for US symbols; INR for `.NS`/`.BO`). FMP gives no currency
   per dividend or per earnings row. A foreign issuer or an ADR whose amounts FMP serves in another
   currency would be mislabelled; this preview cannot detect that. The Indian preview (E12-S3) uses
   INR the same way.
5. **Earnings: one row per instrument and date.** Exact duplicates collapse; two different rows for
   one date keep the latest `lastUpdated`, then the row with more values, then the smallest
   `raw_ref`; the rest are counted and listed. FMP gives no fiscal period and no time of day for
   these rows, so the table has no fiscal-period column.
6. **Partitions are named by venue**: `market=US`, `market=NSE`, `market=BSE` (from the symbol
   suffix). The Indian datasets therefore write `market=NSE/part-0.parquet`.
7. **Every file is checked with `reference_tables.validate_rows`** inside the curator, so a row the
   table would refuse stops the build (the open point "a curator must call `validate_rows`" from
   doc 08 is closed this way).

## Splits (`splits`)

| Measure | Value |
|---|---|
| Responses / raw rows / symbols with rows | 1,653 / 2,858 / 703 |
| Stored rows / instruments | **410** / 78 |
| By type | SPLIT 386 · DEMERGER 16 · BONUS 4 · CONSOLIDATION 4 |
| Not stored: unresolved | 2,433 rows from 622 symbols (all outside our 97-symbol US lake) |
| Not stored: unusable | 14 `stock-dividend` with fewer shares after · 1 empty `splitType` |
| Exact duplicates collapsed / rows with `action_seq > 0` | 0 / 0 |
| Ex-date range stored | 1962-12-17 to 2026-07-01 |
| Reverse splits in the raw data (`stock-split`, numerator < denominator), all symbols | 204 |

Stored rows by year: 1960s 13 · 1970s 45 · 1980s 98 · 1990s 145 · 2000–2009 64 · 2010–2019 17 ·
2020–2026 28.

Spot checks (raw FMP row → stored row):

| Symbol | FMP | Stored |
|---|---|---|
| AAPL | 2020-08-31, 4:1, stock-split | SPLIT 4:1, factor 0.25, `US0378331005@NASDAQ`; also 1987, 2000, 2005 (2:1) and 2014-06-09 (7:1) |
| NVDA | 2024-06-10, 10:1 | SPLIT 10:1, factor 0.1; also 2021-07-20 4:1 and 2007-09-11 3:2 |
| TSLA | 2020-08-31 5:1, 2022-08-25 3:1 | both SPLIT, factors 0.2 and 0.3333 |
| GE (reverse split) | 2021-08-02, 1:8 | CONSOLIDATION 1:8, factor 8.0 |
| GE (spin-offs) | 2023-01-04 1281:1000, 2024-04-02 6269:5000 | DEMERGER, factors 0.7806 and 0.7976 |
| C, AIG (reverse, not in our lake) | 2011-05-09 1:10, 2009-07-01 1:20 | not stored: unresolved with this master |

Points for review:
- FMP lists announced future splits (IQ 2027-01-20, 1:20). A future row is harmless for read-time
  adjustment (only actions on or before the query date adjust earlier bars), but it is a claim as of
  `retrieved_at`, not a fact.
- HON 2026-06-29 is a `spin-off` with factor 1.0488 (above 1), which cannot be a spin-off adjustment.
  Stored as FMP gave it; listed here.
- PARA has 1:10 on 2026-10-27 and 1:100 on 2026-11-23 in the raw data. Not in our lake, so not
  stored; if the extended master maps PARA, review these before promotion.

## Dividends (`dividends`)

| Measure | Value |
|---|---|
| Responses / raw rows / symbols with rows | 1,653 / 85,735 / 871 |
| Stored rows / instruments | **12,883** / 91 |
| By type | CASH_DIVIDEND 12,829 · SPECIAL_DIVIDEND 54 |
| Not stored: unresolved | 72,852 rows from 780 symbols |
| Not stored: unusable | 0 |
| Exact duplicates collapsed / rows with `action_seq > 0` | 0 / 0 (16 before the `Special` mapping, all regular + special pairs, e.g. MSFT 2004-11-15 0.08 and 3.00) |
| Ex-date range stored | 1970-01-19 to 2027-06-11 (20 rows dated 2027: declared, not yet paid) |
| Stored rows with no declaration / record / payment date | 3,344 / 1,352 / 1,361 |

Stored rows per year: about 290 in the early 2000s rising to 390 in 2024–2026; 1970s 611 · 1980s
1,155 · 1990s 1,793 in total.

**Ex-date check.** FMP's `date` is the ex-date. Evidence: the gap from `date` to `recordDate`, in
weekdays (exchange holidays not removed), follows the US settlement cycle exactly where the ex-date
rule says it should:

| Period (by `date`) | Gap 0 | Gap 1 | Gap 2 | Other | Rows |
|---|---|---|---|---|---|
| From 2024-05-28 (T+1: ex-date = record date) | **99.1%** | 0.8% | — | 0.1% | 7,788 |
| 2017-09-05 to 2024-05-27 (T+2: record = ex + 1) | 0.2% | **94.0%** | 5.7% | 0.1% | 18,602 |
| Before 2017-09-05 (T+3: record = ex + 2) | 0.1% | 0.2% | **74.2%** | 25.5% (3–5 weekdays, holidays included) | 51,443 |

7,739 raw rows have no record date.

**Sanity.** AAPL 2023: 2023-02-10 0.23, 2023-05-12 0.24, 2023-08-11 0.24, 2023-11-10 0.24 — sum
**0.95**, all stored as CASH_DIVIDEND with `action_seq` 0. AAPL has 93 raw rows from 1987-05-11.
MSFT 2004-11-15 is stored as CASH_DIVIDEND 0.08 and SPECIAL_DIVIDEND 3.00.

## Earnings dates (`earnings` → `reference/earnings_events`)

| Measure | Value |
|---|---|
| Responses / raw rows / symbols with rows | 1,653 / 109,860 / 1,027 |
| Stored rows / instruments | **10,844** / 88 |
| With an EPS actual / without | 10,653 / 191 (74 dated after 2026-12-22, through 2027-03-18; 117 past rows with no actual) |
| Not stored: unresolved | 98,987 rows from 939 symbols |
| Exact duplicates collapsed | 11 |
| Same-date conflicts (a different row dropped) | 18 — e.g. LOW 1987–1991 (two October-31 rows a year), BKNG 2000-01-27 (−0.0657 kept, −0.36 dropped; same `lastUpdated`, kept by value count then `raw_ref`), MA 2006-08-02 (0.07 kept, −0.2295 dropped) |
| Event-date range | 1985-08-31 to 2027-03-18 |
| First event per instrument | 1980s 48 · 1990s 15 · 2000s 21 · 2010s 3 · 2020s 1 |
| Rows per instrument | median 160; no row cap seen (largest response 170 rows, TXT) |

Rows per year: about 255–300 from 2000 (88 instruments, roughly four a year each, fewer for ETFs).

**Caveats for point-in-time use.**
- **EPS is split-adjusted as served, not as reported.** AAPL 2019-10-30 is 0.76 (reported 3.03
  before the 2020 4:1 split); NVDA 2024-05-22 is 0.61 (reported 6.12 before the 2024 10:1 split).
  Revenue is not affected. The column comment in `reference_tables.EARNINGS_EVENTS` says so.
- No time of day: a reader must treat an event as known only after that day's close.
- Future rows hold estimates only; they change on every refresh.

AAPL, latest stored rows: 2025-10-30 EPS 1.85 (est. 1.73), revenue 102.47 bn; 2026-01-29 2.85;
2026-04-30 2.01; 2026-07-30 2.02; 2026-11-02 2.05 (est. 1.99), revenue 114.48 bn.

## Risks found

- **Ticker reuse.** With one candidate, the resolver ignores dates (its documented contract), so a
  reused ticker's older history attaches to the current holder. AT&T (`T`) shows it: its 2003 rows
  combine two companies' dividends on the same dates. The master would need dated rows per holder
  to fix this; it is not a curator change.
- The `Special` label and the `spin-off` factors are FMP's claims (single source). Promotion should
  rest on the operator reading the lists above.

## Indian splits and dividends (E12-S3)

Ingests `quarantine/fmp/dataset={splits_in,dividends_in}/ingest_date=2026-12-22` over
`in_universe.txt` (2,275 `.NS` symbols); gate reports PASS (1 warning each). All 2,275 symbols
resolve in master build `b282c18839900634`, so nothing is lost to resolution. Files:
`market=NSE/part-0.parquet`.

| Measure | `splits_in` | `dividends_in` |
|---|---|---|
| Raw rows / symbols with rows | 1,800 / 1,020 | 23,865 / 1,762 |
| Stored rows / instruments | **1,798** / 1,020 | **23,865** / 1,762 |
| By type | SPLIT_OR_BONUS 1,733 · CONSOLIDATION 63 · DEMERGER 1 · RIGHTS 1 | CASH_DIVIDEND 23,470 · SPECIAL_DIVIDEND 395 |
| Not stored | 2 rows with no `splitType` (BAJFINANCE 2006-11-13 and 2013-01-23, about 1.03–1.09:1) | 0 |
| Duplicates collapsed / `action_seq > 0` | 0 / 0 | 0 / 0 |
| Date range | 1995-08-14 to 2027-01-11 | 1994-06-03 to 2026-12-22 |

Raw `splitType` in India: 1,788 `stock-split`, 6 `bonus-issue` (all 2:1 or 5:2; mapped like
`stock-dividend`, added after this data was seen), 2 `stock-dividend`, 2 empty, 1 `rights-issue`,
1 `spin-off`. FMP mostly records Indian bonuses as `stock-split`, as the probe found; every Indian
share-count increase is stored as SPLIT_OR_BONUS (doc 08).

Spot checks: RELIANCE 2024-10-28, PERSISTENT 2024-03-28, HDFCBANK 2025-08-26 (2:1) and COFORGE
2025-06-04 (5:1) are stored and match the ledger. RELIANCE dividends 2023–2026: 9.0, 10.0
(2024-08-19; FMP `adjDividend` 5.0 after the bonus), 5.5, 6.0 INR. TCS 2025-01-17 is stored as
CASH_DIVIDEND 10.0 and SPECIAL_DIVIDEND 66.0, which is what TCS declared. `adjDividend` differs from
`dividend` in 7,673 of 23,865 rows.

Ex-date check: from 2024-05-28, 89% of Indian rows have record date = `date` (India completed T+1
in January 2023); before 2017-09-05, 70% have record date one weekday after `date` (T+2). In the
reconciliation, 138 ledger events match FMP on the same date, and the closes in our lake drop on
FMP's date for TATASTEEL, IRCTC and CANBK. FMP's `date` is the ex-date.

Points for review: the RIGHTS row (ACC 1999-05-17) has `price_factor` 0.0855, which cannot be a
rights adjustment; the DEMERGER row is VEDL 2026-04-30 (factor 0.374). Of the dividend rows, 11,310
have no declaration date, 1,592 no record date and 1,788 no payment date.

**Reconciliation with `nse-ca-v1`: FAIL** against the pre-declared gate — 130 of 148 HIGH
ledger events matched (87.8%, threshold 90%); MEDIUM 8 of 10. The bigger finding runs the other
way: FMP has 566 share-count rows the ledger does not, 360 of them of a size the detector can see;
the closes in our lake confirm the ones checked (TATASTEEL, IRCTC, CANBK). Details, every
disagreement and the reviewer notes: `E12-S3-reconciliation.md` / `.json`.

## Not done here

- Nothing promoted; no registry entry written (a person approves each dataset).
- S&P 500 membership (the third part of E12-S2 in doc 14) belongs to another agent's story.
- The US counts above were made with master build `b282c18839900634`. Rerun the previews when the
  extended master lands; the mapping does not change, only the share of symbols that resolve.
