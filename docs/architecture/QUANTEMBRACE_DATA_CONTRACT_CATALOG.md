# QuantEmbrace — Data Contract Catalog

_Discovery date: 2026-12-23 · Companion to `QUANTEMBRACE_CENTRALIZED_MARKET_DATA_PLATFORM_HANDOFF.md`._

Every schema, model, provider mapping and integration boundary that a centralized market-data platform must preserve, migrate deliberately, or map to. Column lists come from code (`PARQUET_SCHEMA`, `TableSpec`, dataclasses, `_build.json`) and from the approved design `docs/fmp/08-canonical-data-model.md`. Where code and the design differ, the code is cited as the truth and the difference is noted.

Conventions used in the lake today:

- Timestamps are timezone-aware; daily bars are stamped at the bar close in the exchange's zone (NSE 15:30 Asia/Kolkata; US 16:00 America/New_York). Provider-derived tables store timestamps as UTC and dates as exchange-local dates.
- Monetary values keep the reported currency in a column; no conversion is stored.
- Missing means null. NaN, infinity and blank required strings are refused by the reference-table validator.
- Schema changes are additive and bump an integer `schema_version`; loaders read one version and refuse others.
- Provider field names appear only inside curators (`services/backtesting/providers/fmp/curators*.py`).

---

## A. Price and bar contracts

### A1. Canonical daily OHLCV (lake)

Source of truth: `scripts/backtest/download_bhavcopy.py PARQUET_SCHEMA`; `scripts/backtest/download_us_eod.py` (US variant); `services/backtesting/data_loader.py CANONICAL_COLUMNS`. Layout `…/ohlcv/market={NSE|US}/segment={EQ|INDICES}/symbol={SYM}/interval={1d}/year={YYYY}/part-0.parquet`, Parquet + Snappy, one file per symbol-year.

| Column | Type | NSE (Bhavcopy) | US (Yahoo) | US FMP root (designed, `curators_prices.py`) |
|---|---|---|---|---|
| `timestamp` | timestamp, tz-aware | 15:30 Asia/Kolkata, trading date | 16:00 America/New_York (early closes also 16:00) | 16:00 New York stored as UTC |
| `symbol` | string | NSE symbol (directory name writes `&`,`/` as `_` in the legacy root) | ticker (`BRK-B`) | FMP ticker (= lake ticker for US) |
| `isin` | string, nullable | present 2016–2018 legacy rows; **null 2019+** | null | null |
| `market` | string | `NSE` | `US` | `US` |
| `segment` | string | `EQ` or `INDICES` | `EQ` (ETFs are EQ) | `EQ` |
| `interval` | string | `1d` | `1d` | `1d` |
| `open`, `high`, `low`, `close` | double | **unadjusted, as traded** | **split-adjusted** | split-adjusted as delivered, two decimals |
| `adj_close` | double | absent | split + dividend adjusted (total return) | null |
| `volume` | int64 | traded quantity | | integer |
| `prev_close` | double | Bhavcopy PREV_CLOSE | previous bar's close (recomputed on merge, seeded from prior year) | previous kept bar's close |
| `delivery_qty`, `delivery_pct` | int64, double | from Bhavcopy DELIV_QTY / DELIV_PER | null | null |
| `source` | string | `bhavcopy` | `yahoo` | `fmp` |
| `trust_level` | string | `HIGH` | `MEDIUM` (label; eligibility is the registry's) | `MEDIUM` |
| `instrument_id` | string, nullable | absent | absent | present (resolver, per bar) |

Not present: the contract's `adj_factor` column (`aws-data-lake-contract.md` §5). Adjustment is applied at read time from a ledger or omitted.

### A2. Intraday OHLCV (Zerodha)

`fetch_zerodha_intraday.py`: same column names as A1 without the delivery fields; `interval` ∈ `1m`, `5m`, `15m`; IST timestamps; `source=zerodha_kite`; `trust_level=HIGH`. Index series under `segment=INDICES` (`NIFTY50`, `INDIAVIX`) use `interval=1d`, volume 0.

### A3. Options and futures chains (NSE F&O Bhavcopy)

`lake/options/underlying=NIFTY/date=<YYYY-MM-DD>/…` and `lake/futures/underlying={NIFTY,BANKNIFTY}/…`, written by `download_fo_bhavcopy.py` and `download_fo_futures.py` from legacy and UDiFF formats. Columns are defined in those scripts only (strikes, expiries, option type, settle, OI); no design doc. Consumers: closed options and futures studies. Treat as application-specific.

### A4. Point-in-time panel (engine view)

`qe/data/panel.py Panel`: `close`, `turnover` (= close × volume), `delivery` (delivery %) as date × symbol frames; index normalised to the market tz (`load_panel(tz=…)`). `qe/strategy/base.py Context` = panel sliced to `now_pos`. `qe.ai` tools read through `ResearchDataAPI(panel, pos)` (`qe/ai/tools/pit.py`).

### A5. Live tick (v1, frozen)

`services/data_ingestion/connectors/base.py NormalizedTick`: `symbol`, `market` (`NSE`|`US`), `last_price`, `bid`, `ask`, `volume`, `timestamp`, `broker`, `raw`, `gap_detected`. Published as `TICK` events (v3.0 envelope, §F2). Persisted: S3 JSONL by market/date/hour; DynamoDB `latest-prices` key `{market}#{instrument}`, TTL 24 h.

### A6. Confirmed candle (v1, frozen)

`services/data_ingestion/candle_stream.py CandleData` → DynamoDB `candle-cache` (TTL 2 h, GSI `cache_bucket`/`candle_open_time`), deterministic `trace_id` = hash(market, symbol, interval, timestamp); `to_bar()` yields the strategy `Bar`.

---

## B. Identity contracts

### B1. Instrument master

`lake/reference/instruments/build=<id>/part-0.parquet` + `_build.json` (`services/backtesting/instrument_master.py`, schema 1; US extension `instrument_us.py`, schema 2 adds rows only).

| Column | Type | Meaning |
|---|---|---|
| `instrument_id` | string | `<ISIN>@<venue>` when an ISIN is known, else `<venue>:<symbol>@<first_seen>` |
| `id_basis` | string | `ISIN` or `SYMBOL` (a SYMBOL id changes if an ISIN is later found) |
| `isin` | string, nullable | validated by format and check digit |
| `venue` | string | `NSE`, `US` (exchange unknown from own files), `NYSE`/`NASDAQ`/`AMEX` for US extension rows |
| `market` | string | `NSE` or `US` (matches `market=` partition) |
| `segment` | string | `EQ`, `INDICES` |
| `symbol` | string | the venue's symbol as used in lake paths |
| `symbol_resolution` | string | `LEGACY_DIR_CONFIRMED`, `LEGACY_DIR_UNRESOLVED`, … |
| `valid_from`, `valid_to` | date, nullable | open-ended allowed |
| `validity_precision` | string | `YEAR` (from directory names), `DAY` (US extension evidence), `NONE` |
| `first_lake_year`, `last_lake_year`, `has_year_gap` | int64, int64, bool | derived from directories |
| `name`, `asset_type`, `currency`, `country` | string, nullable | |
| `sector`, `industry`, `classification_asof` | string, string, date | current classification with capture date; not point-in-time |
| `listing_date`, `delisting_date` | date, nullable | |
| `provider_symbols` | JSON string | e.g. `{"fmp": "RELIANCE.NS", "fmp_bse": "RELIANCE.BO"}` |
| `sources` | JSON string | which source supplied each field group; `fmp_match`, `fmp_raw_ref`, `previous_instrument_id`, `validity_from` |
| `lake_dirs` | JSON string | per lake root: directory name, years, intervals |
| `schema_version` | int64 | 1 (own evidence), 2 (US extension) |

Build order of precedence for Indian rows: NSE equity master → lake directory names → FMP profile (ISIN, sector, BSE cross-listing). A provider value never replaces a master value (build refuses otherwise).

### B2. Resolver contract

`services/backtesting/instrument_resolver.py InstrumentResolver`: `from_lake(data_root)`, `from_rows(rows, build_id)`, `resolve(symbol, on=date|None, key="fmp"|"fmp_bse", strict=False) -> str | None`; `None` is never a guess. `curator_version(base, resolver)` = `"<base>+resolver=<RESOLVER_RULES>+instruments=<build>"`.

### B3. Provider identity views (FMP)

| Table | Key | Notable columns |
|---|---|---|
| `lake/reference/fmp_profiles` | `fmp_symbol` | `isin` (validated), `isin_as_given`, `ipo_date` (unreliable for BSE), `sector`, `industry`, `currency`, `country`, exchange, flags (true/false/null only when FMP said so) |
| `lake/reference/fmp_delisted` | (`fmp_symbol`, `delisted_date`) | dates stored as given, including future dates and 1970-01-01 |
| `lake/reference/fmp_symbol_changes` | (`change_date`, `old_symbol`, `new_symbol`) | |
| `lake/reference/fmp_sp500_current` | `fmp_symbol` | |

### B4. NSE equity master

`backtest-data/reference/symbol_map/equity_l.csv`: SYMBOL, NAME, SERIES, DATE OF LISTING, ISIN, FACE VALUE; 2,392 rows; no history.

### B5. v1 universe snapshot (frozen)

`services/shared/universe/models.py UniverseSnapshot`: immutable `approved_symbols` frozenset, `decisions` tuple with reason codes, per `(mode, date)`, SHA-256 checksum; stored in DynamoDB under `PAPER#*` / `LIVE#*` namespaces, TTL 30 d; modes `PAPER_SAFE_START`, `PAPER_EXPAND`, `LIVE_ADVANCED` (`configs/universe_modes.yaml`).

---

## C. Reference-data contracts (`services/backtesting/reference_tables.py`)

Every table carries the provenance columns from `providers/promote.py`: `provider`, `provider_dataset`, `raw_ref` (ingest directory + request hash), `retrieved_at` (UTC), `schema_version`.

### C1. Corporate actions, schema 2 (ADR-054)

Path `lake/reference/corporate_actions/dataset=<splits|dividends|splits_in|dividends_in>/build=<id>/market=<M>/part-0.parquet`. Key (`instrument_id`, `action_type`, `ex_date`, `action_seq`).

| Column | Type | Rule |
|---|---|---|
| `instrument_id` | string | required (unmappable actions are counted, not stored) |
| `action_type` | string | SPLIT, BONUS, SPLIT_OR_BONUS, CONSOLIDATION, CASH_DIVIDEND, SPECIAL_DIVIDEND, DEMERGER, RIGHTS |
| `ex_date` | date | effective date for prices |
| `action_seq` | int64 ≥ 0 | numbers distinct same-type rows on one ex-date in a fixed order |
| `announcement_date`, `record_date`, `payment_date` | date, nullable | |
| `ratio_numerator`, `ratio_denominator` | float64, together or not at all, > 0 | shares after : shares before (2-for-1 split and 1:1 bonus are both 2:1) |
| `cash_amount`, `currency` | float64 ≥ 0, string | per share; declared (not split-restated) |
| `price_factor` | float64 > 0, nullable | multiplier applied to earlier prices |
| `corroboration` | string, required | SINGLE_SOURCE, CONFIRMED_BY:<provider>, CONFLICT:<detail> |

FMP mapping (`curators_actions.py`): `splitType` decides the type; India `stock-split` with numerator > denominator → SPLIT_OR_BONUS; `spin-off`, `rights-issue`, blank are counted and not stored unless mapped.

### C2. Earnings events, schema 1

Path `lake/reference/earnings_events/dataset=earnings/build=<id>/market=US/part-0.parquet`. Key (`instrument_id`, `event_date`). Columns: `symbol`, `eps_actual`, `eps_estimated`, `revenue_actual`, `revenue_estimated`, `currency` (required when any value set), `provider_last_updated`. FMP EPS is split-adjusted as served; future-dated rows are claims as of retrieval.

### C3. Index membership, schema 1

Path `lake/reference/index_membership/dataset=sp500_constituent_history/build=<id>/…`. Key (`index_id`, `member_symbol_raw`, `effective_from`). Columns: `instrument_id` (nullable), `effective_to` (inclusive, ≥ from), `announced_date`, `change_reason` (free text; `added: not in the source` marks an unknown start that every reader must handle by `include_unknown_start`). Curator version includes the instruments build it was mapped with.

### C4. Fundamentals, schema 1

Path `lake/fundamentals/dataset=<d>/build=<id>/market=<M>/statement=<income|balance|cashflow>/freq=<annual|quarter>/symbol=<S>/part-0.parquet`. Key unique per file (statement and frequency are in the path).

| Column | Type | Rule |
|---|---|---|
| `instrument_id`, `symbol` | string | symbol without `.NS` suffix |
| `fiscal_year` | int64 | as the company labels it |
| `fiscal_period` | string | FY, Q1–Q4 |
| `period_end` | date | required |
| `reported_currency` | string | required; no conversion |
| `filing_date` | date, nullable | as provider gives it |
| `accepted_at` | timestamp, nullable | stored, never used (no timezone from FMP) |
| `available_at` | timestamp UTC, nullable | session open strictly after the base date; null iff quality NONE; never on or before `period_end` |
| `available_at_quality` | string | FILED, ANNOUNCED, FIRST_SEEN, ESTIMATED, NONE |
| `first_seen_at` | timestamp | our ingestion's first sight |
| `revision` | int64 ≥ 0 | 0 in a curated build; loaders number 0, 1, … across pinned builds by `first_seen_at` |
| `values_hash` | string | `vh1:` + SHA-256 of the numeric fields |
| `revenue`, `gross_profit`, `operating_income`, `net_income`, `eps_diluted`, `total_assets`, `total_debt`, `shareholders_equity`, `operating_cash_flow`, `capex` | float64, nullable | fixed core set for all statements |
| `extra` | JSON object string | every remaining provider field |

Rules (`services/backtesting/pit.py`): `available_at` is the open of the first session strictly after the base date (US 09:30 New York; NSE 09:15 Kolkata). FILED (US only; filing date > period end, not after retrieval), ANNOUNCED (NSE results-announcement date join, `announcement_dates.py`), FIRST_SEEN (within 120/180-day windows), ESTIMATED (period end + 60/90 days; opt-in only), NONE. US sessions use a weekday rule; NSE uses calendar v1. Revisions after the first are floored at the session after their own `first_seen_at`.

Derived metrics (ratios, key metrics) are not stored; they are recomputed at read time (design `docs/fmp/08` §5).

---

## D. Governance artifact contracts

### D1. Data snapshot manifest (`qe/data/snapshot.py`)

`<lake_root>/_snapshots/ds-<16hex>.json`: `snapshot_id`, `created_utc`, `scope` (free-form; for corrected lakes includes `calendar_version`, `calendar_digest`; for builds includes the build id, trust and approval), `n_files`, `files[] = {path (relative to lake root), size, sha256}`. `snapshot_id = "ds-" + sha256("\n".join(f"{path}:{size}:{sha256}"))[:16]`; recomputed on load; written once.

### D2. Build record (`providers/promote.py` `_build.json`)

`build_id` (from content fingerprint and curator version), `builder_version` or `curator_version` (e.g. `4+resolver=2+instruments=eb4f63ce5c8022df`), `columns[] = {name, type, nullable}`, `approval = {trust_state, backtest_eligible, eligibility_note, approved_by, approved_on}` copied from the registry, `curation` (drop and collision counts), file hashes, `content_fingerprint`, schema metadata. A build is never modified; `verify_build` re-hashes.

### D3. Session calendar (`qe/data/session_calendar.py`, schema `nse_session_calendar/1`)

`calendar_version`, `coverage [start, end]`, `digest` (SHA-256 over version, coverage, entries; re-checked on load), `provenance`, `entries[]` of `SessionInfo`: `calendar_date`, `is_session`, `session_type` (REGULAR | SPECIAL | HOLIDAY), `governing_session_date`, `source`, `source_reference`, `calendar_version`, `status` (CONFIRMED | UNVERIFIED | UNKNOWN), `reason_code`. Invariants: a session is CONFIRMED and not HOLIDAY and governs itself. Versions are immutable; `save_calendar` refuses to overwrite.

### D4. Corporate-action ledger (`qe/ai/tools/corporate_actions.py`, `corporate_actions_v2.py`)

Schemas `corporate_action_ledger/1` and `/2`: `ledger_version`, `detector`, `source_snapshot_id`, `calendar_version`, `digest`, `changes_vs_previous` (v2), `entries[] = {symbol, ex_date, kind (SPLIT_OR_BONUS | CONSOLIDATION), factor, confidence (HIGH | MEDIUM), evidence…, snap_source (v2), price_evidence (v2)}`, `demoted[]` (v2). Bound to one snapshot; the loader refuses a run pinned to a different snapshot. The v1 reader rejects schema `/2`.

### D5. Provider dataset registry (`governance/providers/fmp-datasets.toml`, `providers/registry.py`)

`schema_version = 1`, `provider`, then `[datasets.<name>]` with `trust_state` (QUARANTINED | VALIDATED | PROMOTED | RESEARCH_ONLY | REJECTED), `backtest_eligible` (true only with PROMOTED), `eligibility_note` (required when a promotable dataset is not eligible), `gate_report` (path relative to `backtest-data/`), `gate_report_sha256`, `approved_by` (a person; placeholders rejected, `REHEARSAL_APPROVER` refused for the real lake), `approved_on` (unquoted date), `refresh`, `notes`. Edited only by a person; one approval covers one ingest.

### D6. Endpoint catalog (`services/backtesting/providers/fmp/catalog.toml`, `providers/catalog.py`)

Per dataset: `path`, fixed `params`, `scope` keys, `markets` (`GLOBAL`, `IN`, `US`), `paging` (none | page | date_window), `row_cap`, `max_pages`, `cap_bytes`, `content_type` (json | csv), `required_fields`, field types, `end_of_list_status` + `end_of_list_text` (profile_bulk only), `min_interval_s` (300 for `eod_bulk`, `income_statement_bulk`), `evidence`. Unknown keys rejected.

### D7. Usage ledger (`governance/providers/fmp-usage.jsonl`, `providers/usage.py`)

One JSON line per request sent: `ts_utc`, `provider`, `dataset`, `job_id` (`trial:<name>:…` for trials), `status`, `wire_bytes`, `decoded_bytes`, `truncated`. Never parameters or the key. Trailing-30-day totals gate new jobs (ceiling 75 GB decoded).

### D8. Ingest manifest (`providers/ingest.py`)

`_manifest.jsonl` one line per request: dataset, params without the key, request hash, status, sizes, `sha256` of decoded body, `retrieved_at`, `problem`, `error_excerpt` (first 200 bytes of a refusal, key scrubbed), `recovered`. `_runs.jsonl` per run; `_summary.json` latest run. Response files `responses/<request_hash>.<json|csv>.gz`.

### D9. Gate report (`providers/validate.py`)

`_gate_report.json` (deterministic, no wall clock): `verdict` (PASS | FAIL), `content_fingerprint`, `findings[] = {check, severity (ERROR | WARN | INFO), message, examples}`, counts, scope completeness, field inventory, date range. `_gate_report.md` renders it and carries the JSON's SHA-256.

### D10. Experiment registry (`qe/research/registry.py`, `governance/experiment-registry.jsonl`)

`experiment_id = "exp-" + sha256(name + "\n" + hypothesis)[:12]`, `family`, `hypothesis`, `name`, `registered_utc`, `family_experiment_count`, `run = {code_sha, config_hash, data_snapshot_id, session_id, engine_metrics, engine_pass, v1_pass}`.

### D11. Raw Bhavcopy manifest (`download_bhavcopy.py`)

`raw/bhavcopy/ingest_date=<D>/_manifest.json`: per file `sha256`, `url`, `size`, `downloaded_at`, `format` (`legacy_cm` | `sec_bhavdata_full`), row count, trust. The corrected lake adds `_calendar/quarantine.jsonl`: requested date, source date, path, sha256, size, reason (`SOURCE_DATE_STALE` | `SOURCE_DATE_FAR_STALE`), calendar version and digest, validation timestamp.

---

## E. Document and research contracts

### E1. NSE announcement (raw and curated)

Raw wrapper `{fetched_at (tz-aware), source, endpoint, record}` where `record` is NSE's verbatim JSON (`an_dt`, `exchdisstime`, `desc`, `attchmntText`, `attchmntFile`, `sm_name`, `symbol`, `old_new`, `seq_id`, …). Curated `Document` (`qe/ai/corpus/models.py`): `doc_id` = hash(symbol, knowledge_ts, headline), `symbol`, `knowledge_ts` = max(`exchdisstime`, `an_dt`) in IST (date-only → 23:59:59 IST), `fetched_at`, `ingested_at`, `headline`, `body` (sanitised), `raw_sha256`, screen status. No version history exists at the source.

### E2. Results-announcement dates (`services/backtesting/announcement_dates.py`)

Per (NSE symbol, period end): earliest qualifying announcement date (category in RESULT_CATEGORIES, text names a month-end period, not a delay notice). Used to upgrade Indian fundamentals rows to ANNOUNCED at load time.

### E3. Research evidence and signals (`qe/ai/models/`)

`Evidence(id, value, hash, knowledge_ts, …)` — every tool result is asserted point-in-time against the information cutoff; `ResearchSignal` v1; `RUN_MANIFEST.information_set` declares per-source status (`AVAILABLE_PIT_SAFE`, `UNAVAILABLE_NOT_LOADED`, `UNAVAILABLE_NO_PIT_COVERAGE`, `UNAVAILABLE_STALE`, `NOT_PINNED`) and the contamination rule (model cutoff + 90 days).

---

## F. Streaming and operational contracts (v1, frozen)

### F1. Kafka topics (`services/shared/events/schemas.py`, `architecture/system_design.md`)

`ticks.nse`, `ticks.us`, `signals.pending`, `signals.enriched`, `signals.approved`, `orders.events`, `risk.kill-switch`, `ops.audit`, `alpha.opportunities`; each with `.retry` and `.dlq`.

### F2. Event envelope v3.0 / v4.0

`event_id` (uuid4), `trace_id` (set at tick, propagated to fill), `event_type` (TICK, SIGNAL_PENDING, SIGNAL_ENRICHED, SIGNAL_APPROVED, ORDER_FILLED, …), `schema_version` ("3.0"; "4.0" for enriched), `source`, `published_time` (ISO 8601 UTC). `paper_trade` must be a JSON boolean on signal events (validated; nulls go to DLQ).

### F3. Signal, EnrichedSignal, FeatureSet

`services/shared/models/signal.py Signal`: `symbol`, `market`, `direction`, `quantity`, `confidence`, `strategy_name`, `signal_id`, `generated_at`, `status`, `price_at_signal`, `stop_loss`, `take_profit`, `paper_trade`, `metadata`. `EnrichedSignal` adds `regime`, `regime_confidence`, `quality_score`, `filtered`, `enriched_at`, `enrichment_latency_ms`, `model_versions`. `FeatureSet` (schema 1): `symbol`, `market`, `interval`, `candle_time`, `candle_count`, `computed_at`, `rsi_14`, `ema_9`, `ema_21`, `vwap`, `atr_14`, `adx_14`, `macd`, `macd_signal`, `macd_hist`, `volume_ratio` (all Optional).

### F4. DynamoDB key schemas (Terraform `modules/dynamodb`)

Most tables `PK`/`SK` string keys; `strategy-state` keyed (`strategy_name`, `symbol`); GSIs on `orders` (`signal_id`; `order_status`+`created_at`; `account_id`+`created_at`; `symbol`+`order_status`), `candle-cache` (`cache_bucket`+`candle_open_time`), `signal-outbox` (`status`+`approved_at`).

---

## G. Engine configuration contracts

### G1. `RunConfig` (`qe/config.py`, frozen pydantic, `extra="forbid"`)

`name`, `mode` (null | sim | paper), `start_date`, `end_date`, `universe {market, segment, symbols | null}`, `data {lake_root, interval}`, `journal_dir`, `seed_nav`, `strategy {kind: factor_book | risk_parity_lite, …}`, `risk {…}`, `gates`, `experiment`, `walk_forward`. `config_hash = sha256(canonical_json)`; the hash is the session identity (ADR-042: any default change moves every hash).

### G2. Research config (`qe/ai/config.py`, `configs/qe_ai_research*.yaml`)

`schema_version: qe_ai_research/1`, `book_config` (read-only pointer), `research_mode`, `backend`, model profiles with `knowledge_cutoff`, `budget`, `guard_days`, `max_symbols`, `mask_identifiers`, optional `data_source {dataset, snapshot_id, calendar_version}` and `corporate_actions: v1`; own hash, never part of `RunConfig`.

### G3. Journal (`qe/journal.py`)

JSONL, one file per session, `seq` monotonic, first record `SESSION_START` with `config_hash`, config echo, `code_sha`, `data_snapshot_id`; last `SESSION_END`. Readers reject gaps.

---

## H. Provider → canonical mappings in force

| Provider field or convention | Canonical | Where |
|---|---|---|
| Bhavcopy `DATE1`, `OPEN_PRICE`, `HIGH_PRICE`, `LOW_PRICE`, `CLOSE_PRICE`, `PREV_CLOSE`, `TTL_TRD_QNTY`, `DELIV_QTY`, `DELIV_PER`, `SERIES == EQ` | A1 NSE columns | `download_bhavcopy.py _parse_bhavcopy` |
| Legacy `cm…bhav.csv` `TOTTRDQTY`, `ISIN`, `TIMESTAMP` | A1 (ISIN populated) | `_parse_legacy_bhavcopy` |
| Yahoo `chart.result.indicators.quote.*`, `adjclose`, `events.dividends/splits` | A1 US | `download_us_eod.py parse_yahoo` |
| Nasdaq chart `data.chart[]` | verifier frame | `parse_nasdaq` |
| Kite `historical_data` candles | A2 | `fetch_zerodha_intraday.py _candles_to_frame` |
| FMP `profile-bulk` rows | B3 `fmp_profiles` | `fmp/curators.py profile_row` |
| FMP `delisted-companies`, `symbol-change`, `sp500-constituent`, `historical-sp500-constituent` | B3, C3 | `curators_reference.py` |
| FMP `splits` (`numerator`, `denominator`, `splitType`), `dividends` (`dividend`, not `adjDividend`), `earnings` | C1, C2 | `curators_actions.py` |
| FMP `income-statement`, `balance-sheet-statement`, `cash-flow-statement` (`period` FY/Q1–Q4, `filingDate`, `acceptedDate`, `reportedCurrency`, line items) | C4 | `curators_fundamentals.py` |
| FMP `historical-price-eod/full` | A1 FMP root | `curators_prices.py` (designed; gate FAIL) |
| NSE announcement `an_dt`, `exchdisstime`, `desc`, `attchmntText` | E1, E2 | `qe/ai/corpus/ingest.py`, `announcement_dates.py` |
| FMP symbol suffix `.NS`, `.BO` | `provider_symbols.fmp`, `.fmp_bse` | `instrument_enrichment.py`, resolver keys |

---

## I. Integration boundaries that exist in code

| Boundary | Enforced by | Consequence for a platform |
|---|---|---|
| `qe` and `qe.ai` contain no network code; `qe.ai` imports only an allowlist of `qe` modules; `backtesting`, `os.environ`, `subprocess`, network libraries banned | `tests/qe/ai/test_ai_boundary.py` (AST walk) | A platform client used by qe must be file-based or an allowlisted `qe.data` module |
| Engine never imports `qe.ai`; `qe.ai` writes only to its own journals, reports and cache | same; `qe/ai/paths.py safe_write_path` | No research-plane process may write engine state |
| `promote` is the only path into a lake root; refuses without a person's approval of this exact gate report; writes only new `build=` directories | `providers/promote.py`, `registry.py` | Platform promotion must keep the human gate |
| Research loaders refuse ineligible builds without an explicit, journaled opt-in | `fundamentals_loader.py`, `qe/data/fundamentals.py` | `backtest_eligible` semantics must survive migration |
| Snapshot id recomputed on load; pinned reads re-hash bytes | `qe/data/snapshot.py`, `pinned_build.py` | Versioning must be content-addressed |
| Paper and live brokers are distinct types; `LiveBroker` unconstructible without a `LiveGateToken` | `qe/execution.py`, `qe/live_gate.py` | Out of platform scope; never to be touched by data work |
| v1 services communicate only via Kafka; SQS banned by ruff TID251 | `pyproject.toml` | Only relevant if v1 is revived |
| Lab registry refuses live/paper table names | `services/backtesting/run_registry.py` | Namespace isolation pattern worth copying |
