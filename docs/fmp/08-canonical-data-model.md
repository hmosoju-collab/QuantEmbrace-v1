# 08 — Canonical Data Model

Status: APPROVED by the operator 2026-12-21. Column lists are the approved design; exact types are settled in the implementing story.

## 1. Rules for every new table

| Rule | Detail |
|---|---|
| Identity | Rows carry `instrument_id`. Tickers are attributes |
| Provenance | `provider`, `provider_dataset`, `raw_ref` (ingest directory plus request hash), `retrieved_at` (UTC) |
| Time | Each kind of time has its own column (doc 11). Timestamps are timezone-aware; dates are exchange-local dates with the exchange recorded |
| Currency | Monetary values keep the reported currency in a column. No conversion is stored |
| Schema version | `schema_version` integer per table; additive changes only |
| Provider neutrality | Column names are ours. Provider field names appear only in the adapter's mapping file |
| Immutability | Curated files are written once per build. A rebuild writes a new build directory and a new snapshot |

## 2. Instrument master — `lake/reference/instruments/`

Purpose: one row per listing per validity period. Fixes the ticker-keyed lake without rewriting it.

| Column | Meaning |
|---|---|
| `instrument_id` | Stable internal key: `<ISIN>@<venue>` when an ISIN is known, else `<venue>:<symbol>@<first_seen>` |
| `isin` | Null allowed; nullness is reported |
| `venue` | `NSE`, `BSE`, `NYSE`, `NASDAQ`, `AMEX`, … |
| `market` | `NSE` or `US`, matching the lake's `market=` partition |
| `symbol` | The venue's own symbol, as used in lake paths |
| `valid_from`, `valid_to` | Period the symbol mapped to this instrument; open-ended allowed |
| `name`, `asset_type` | Equity, ETF, index |
| `currency`, `country` | |
| `sector`, `industry`, `classification_asof` | Current classification with the date we captured it; not historical |
| `listing_date`, `delisting_date` | |
| `provider_symbols` | Map of provider to that provider's symbol, for example `{"fmp": "RELIANCE.NS"}` |
| `sources` | Which provider supplied each field group |

Build order of precedence for Indian rows: NSE equity master, then lake directory names (for symbols no longer in the master), then FMP profile for ISIN, sector and BSE cross-listing.

Relationship to existing data: the lake keeps `symbol=` partitions. Loaders join to the master on `(market, symbol, date within validity)`.

As built in E08-S1 (2026-12-21, `services/backtesting/instrument_master.py`, schema version 1), from our own files only. Columns added to the list above, each because the evidence required saying so:

| Column | Why |
|---|---|
| `id_basis` | `ISIN` or `SYMBOL`. A symbol-based `instrument_id` changes if an ISIN is added later |
| `segment` | The lake's `segment=` partition (`EQ`, `INDICES`) |
| `symbol_resolution` | The legacy lake wrote `&` as `_` in directory names. `LEGACY_DIR_CONFIRMED` rows were mapped back to the NSE symbol; `LEGACY_DIR_UNRESOLVED` rows keep the directory name |
| `validity_precision`, `first_lake_year`, `last_lake_year`, `has_year_gap` | Validity comes from `year=` directory names, so it is exact to the year only. A gap may be a suspension or a reused ticker |
| `lake_dirs` | Per lake root: the directory name, years and intervals. This is how a loader finds `M&M` under `symbol=M_M` |
| `schema_version` | Rule in section 1 |

Differences from the list above: `venue` is `US` for US rows (the exchange is not in our files); `provider_symbols` and `sources` are JSON strings; the provider provenance columns of section 1 do not apply to rows derived from our own files — `sources` and the build's `_build.json` (input file hashes) carry it instead.

Enrichment from FMP (story E12-S1, built 2026-12-22, awaiting review; `services/backtesting/instrument_enrichment.py`). Source: a promoted build of a new table `lake/reference/fmp_profiles` (one row per FMP symbol, mapped from `profile_bulk` by the curator in `providers/fmp/curators.py`; current reference fields only, no prices). Rules: ISIN match first, then the exact `<symbol>.NS`; never a name match. A value from the NSE equity master is never replaced; the build computes the count of replaced values and refuses anything but 0. New keys inside existing columns, no new column, schema version unchanged: `provider_symbols.fmp` (the `.NS` listing) and `provider_symbols.fmp_bse` (the BSE cross-listing); `sources.fmp_match`, `sources.fmp_raw_ref`, `sources.previous_instrument_id`. A preview from unapproved quarantine data can be reported but never built. First preview: `evidence/E12-S1-enrichment-preview.md`.

## 3. Corporate actions — `lake/reference/corporate_actions/`

| Column | Meaning |
|---|---|
| `instrument_id` | |
| `action_type` | `SPLIT`, `BONUS`, `SPLIT_OR_BONUS`, `CONSOLIDATION`, `CASH_DIVIDEND`, `SPECIAL_DIVIDEND`, `DEMERGER`, `RIGHTS` |
| `ex_date` | Effective date for prices |
| `announcement_date`, `record_date`, `payment_date` | Null when the provider does not give them |
| `ratio_numerator`, `ratio_denominator` | For share-count actions |
| `cash_amount`, `currency` | For dividends |
| `price_factor` | Multiplier applied to earlier prices |
| provenance columns | |
| `corroboration` | `SINGLE_SOURCE`, `CONFIRMED_BY:<provider>`, `CONFLICT:<detail>` |

The detector ledger in `governance/corporate_actions/` stays as it is and stays authoritative for the consumers that pin it. This table is a second, wider source; reconciliation between the two is a report, and a new ledger version is a human decision.

FMP reports bonus issues as splits. They are stored as `SPLIT_OR_BONUS`, matching the ledger's own kind.

## 4. Index membership — `lake/reference/index_membership/`

| Column | Meaning |
|---|---|
| `index_id` | `SP500` to start |
| `instrument_id` | Null allowed when a historical member cannot be mapped; the raw symbol is kept |
| `member_symbol_raw` | |
| `effective_from`, `effective_to` | |
| `announced_date` | When the provider gives it |
| `change_reason` | |
| provenance columns | |

## 5. Fundamentals — `lake/fundamentals/`

Layout: `market=<M>/statement=<income|balance|cashflow>/freq=<annual|quarter>/symbol=<S>/part-0.parquet`.

| Column | Meaning |
|---|---|
| `instrument_id`, `symbol` | |
| `fiscal_year`, `fiscal_period` | As the company labels them |
| `period_end` | |
| `reported_currency` | |
| `filing_date`, `accepted_at` | As the provider gives them |
| `available_at` | When the row may be used; derived by rule (doc 11) |
| `available_at_quality` | `FILED`, `ANNOUNCED`, `FIRST_SEEN`, `ESTIMATED`, `NONE` |
| `first_seen_at` | The first time our own ingestion saw this period |
| `revision` | 0 in a curated build; the loader numbers versions 0, 1, … across pinned builds (E15-S2) |
| `values_hash` | Hash of the numeric fields, used to detect revisions |
| line items | A fixed core set with our names (`revenue`, `gross_profit`, `operating_income`, `net_income`, `eps_diluted`, `total_assets`, `total_debt`, `shareholders_equity`, `operating_cash_flow`, `capex`, …) |
| `extra` | The remaining provider fields as a JSON string, so nothing is dropped |
| provenance columns | |

Revisions are rows, not overwrites: the table keeps every version it has seen, and the point-in-time loader picks the latest version with `available_at` on or before the query date.

Derived metrics (ratios, key metrics) are not stored from FMP. They are recomputed from statements and prices at read time so that their timing follows the same rule. FMP's derived values may be kept in bronze for comparison.

### As built in E08-S2 (2026-12-22, `services/backtesting/reference_tables.py`, schema version 1 for all three tables)

Schemas, row validation and a loader that fails on an unknown or missing column, a different schema version, or a build modified after it was written. No curator writes these tables yet. Decisions where the list above left the type or nullability open:

| Table | Decision |
|---|---|
| Corporate actions | `instrument_id` required (an unmappable action is not stored here). Ratio terms float64, given together or not at all, both > 0; direction documented as shares after : shares before (2-for-1 split and 1:1 bonus are both 2:1) but not enforced. `cash_amount` float64 per share, >= 0, needs `currency`. `price_factor` > 0 when set. `corroboration` required. Key: (`instrument_id`, `action_type`, `ex_date`) — superseded by schema 2 (below) |
| Index membership | Key: (`index_id`, `member_symbol_raw`, `effective_from`), on the raw symbol because `instrument_id` may be null. `effective_to` inclusive, >= `effective_from`. `index_id` and `change_reason` free text |
| Fundamentals | `fiscal_year` int64; `fiscal_period` free text; `period_end`, `reported_currency`, `first_seen_at`, `revision` (>= 0), `values_hash`, `extra` (a JSON object) required. `available_at` null if and only if `available_at_quality` is NONE. One fixed set of ten line items for all statements. Statement and frequency live in the path only, so the key is unique per file |
| All | Missing means null: NaN, infinity and blank required strings are refused. The row's `schema_version` must equal the table's |

Not enforced yet: "`available_at` after `period_end`" (needs the E15-S1 time-of-day rule). `promote` applies only the column checks today; a curator for these tables must call `validate_rows` (decide in E12-S2). The loader re-verifies the whole build per file, which E11-S2 will need to avoid for thousands of fundamentals files.

### Changes in E12-S2, E15-S1/S2 and E11-S2 (2026-12-22)

- **Corporate actions → schema version 2 (ADR-054).** New required `action_seq` (int64, ≥ 0); key
  (`instrument_id`, `action_type`, `ex_date`, `action_seq`). Identical provider rows collapse; distinct same-type
  rows on one ex-date are numbered in a fixed order (cash amount, ratio, record, payment and announcement dates,
  `raw_ref`). No version-1 build was ever written.
- **New table `reference/earnings_events`** (schema 1): `instrument_id`, `symbol`, `event_date`, `eps_actual`,
  `eps_estimated`, `revenue_actual`, `revenue_estimated`, `currency` (required when any value is set),
  `provider_last_updated`; key (`instrument_id`, `event_date`). FMP's EPS is split-adjusted as served.
- **Fundamentals:** "`available_at` after `period_end`" is now enforced (`pit.available_after_period_end_problem`).
  `revision` is 0 in a curated build; the point-in-time loader assigns 0, 1, … across the builds it is pinned to,
  ordered by `first_seen_at` (a build is one observation). `values_hash` is `pit.values_hash` ("vh1:" + SHA-256).
- **Every curator calls `validate_rows`**, so the table rules run at promotion, not only the column checks.
- **Tables fed by several datasets are partitioned `dataset=<name>`** (ADR-055).

## 6. Prices — unchanged, plus one new root

| Table | Change |
|---|---|
| `lake/ohlcv/**` and `lake_v2/nse-cal-v1/ohlcv/**` | None. Same schema, same files |
| `lake_v2/us-fmp-v1/ohlcv/market=US/segment=EQ/…` | New root, same canonical columns as today's US lake. `source` is `fmp`. Built only if the validation gate passes |

Adjusted and total-return series are computed at read time from unadjusted or split-adjusted prices plus the corporate-actions table, as today.

## 7. Provider dataset registry — `governance/providers/fmp-datasets.toml`

One entry per FMP dataset we use. A person edits this file; no code writes it.

As built in E09-S5 (2026-12-21), pending operator confirmation of two changes from the approved design:

- The file is TOML, not YAML, for the same reason as the endpoint catalog (the provider package is standard-library-only).
- `endpoint`, `params_template`, `markets`, `row_cap` and `paging` are not repeated here. They live in the catalog (`services/backtesting/providers/fmp/catalog.toml`), so the two files cannot disagree. The registry holds only what a human decides.
- Added: `gate_report_sha256`. An approval names one gate report by path and hash, so it covers exactly one ingest.

| Field | Meaning |
|---|---|
| `dataset` | Our name, for example `us_income_statement_quarter` |
| `endpoint`, `params_template` | |
| `markets` | |
| `trust_state` | `QUARANTINED`, `VALIDATED`, `PROMOTED`, `RESEARCH_ONLY`, `REJECTED` |
| `backtest_eligible` | Boolean, with the reason when false |
| `gate_report`, `gate_report_sha256` | Path and SHA-256 of the report that justified the state |
| `approved_by`, `approved_on` | A human, per the governance rule |
| `row_cap`, `paging` | What the adapter must assume |
| `refresh` | Cadence and method |

## 8. Entity relationships

```mermaid
erDiagram
  INSTRUMENT ||--o{ OHLCV_BAR : "market+symbol+date"
  INSTRUMENT ||--o{ CORPORATE_ACTION : instrument_id
  INSTRUMENT ||--o{ FUNDAMENTAL_ROW : instrument_id
  INSTRUMENT ||--o{ INDEX_MEMBERSHIP : instrument_id
  PROVIDER_DATASET ||--o{ RAW_INGEST : dataset
  RAW_INGEST ||--o{ CORPORATE_ACTION : raw_ref
  RAW_INGEST ||--o{ FUNDAMENTAL_ROW : raw_ref
  RAW_INGEST ||--o{ INDEX_MEMBERSHIP : raw_ref
  SNAPSHOT }o--o{ OHLCV_BAR : pins
  SNAPSHOT }o--o{ FUNDAMENTAL_ROW : pins
```

## 9. Acceptance criteria

- No existing Parquet file changes hash.
- Every new table has a written schema with `schema_version`, and a loader test that fails on an unknown column.
- Every row in a new table resolves `raw_ref` to a file that exists.
- The instrument master covers 100% of symbols in the corrected NSE lake and the US lake, with the share lacking an ISIN reported.
