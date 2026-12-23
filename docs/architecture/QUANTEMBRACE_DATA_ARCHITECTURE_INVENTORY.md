# QuantEmbrace — Data Architecture Inventory

_Discovery date: 2026-12-23 · Companion to `QUANTEMBRACE_CENTRALIZED_MARKET_DATA_PLATFORM_HANDOFF.md`._

A concise, path-level inventory of everything in QuantEmbrace that acquires, stores, validates, serves or consumes market data. Every row is observed in the repository or on disk. Status words: **Live** (used by a current consumer), **Built** (code and tests exist, no consumer yet), **Frozen** (v1 fallback, not run), **Designed** (documents only).

---

## 1. Planes and runtimes

| Plane | Code | Runtime | Status |
|---|---|---|---|
| v2 research and paper engine | `qe/` | One Python process on the operator's Mac; `python -m qe …` | Live (cadence stalled since 2026-07-15) |
| Advisory AI layer | `qe/ai/` | `python -m qe.ai …`; fake LLM backend by default | Live, weight 0 |
| Research-plane libraries and CLIs | `services/backtesting/`, `scripts/backtest/`, `scripts/paper/` | Operator-run scripts; two interpreters (`python3` std-lib for FMP plan/fetch/validate; pyenv 3.11.8 for pyarrow and `qe`) | Live |
| v1 intraday trading stack | `services/{data_ingestion,strategy_engine,ai_engine,risk_engine,execution_engine,alpha_engine,monitoring_agent,shared}` | docker-compose (Redpanda, LocalStack) locally; EC2 ASGs + MSK in Terraform (deployment unverified) | Frozen |
| AWS backtesting lab | `services/backtesting/{replay_engine,run_registry,checkpoint_manager,walk_forward,execution_simulator,model_dataset_builder,metrics_engine,report_writer,genai/}.py`; `infra/terraform/modules/*_backtest` | Never deployed; superseded by `qe study` | Built / Designed |

Frontend: none. Web API: none for market data. User authentication: none (single operator).

---

## 2. Storage inventory

### 2.1 Local data estate (`backtest-data/`, gitignored, iCloud-synced; sizes apparent, 2026-12-23)

| Path | Contents | Size | Files | Status |
|---|---|---|---|---|
| `raw/bhavcopy/ingest_date=*/` | Verbatim `sec_bhavdata_full_DDMMYYYY.csv` (2019+) and legacy zips (2016–2018) + `_manifest.json` (sha256, url, size, downloaded_at); 5 ingest dates (2026-06-14, 06-15, 07-08, 07-15, 10-01) | part of 817 MB raw | ~2,562 | Live |
| `raw/fo_bhavcopy/`, `raw/fo_futures/` | F&O Bhavcopy manifests | — | — | Live (track closed) |
| `raw/zerodha_indices/`, `raw/zerodha_intraday/` | Manifests (per symbol/interval, bars per year, sha256, fetched_at, licence note) | — | — | Live |
| `raw/nse_announcements/ingest=*/announcements.jsonl` | Immutable raw announcement batches (2 batches, Sept 2026) | 0.3 MB | 2 | Live |
| `raw/fmp_probe/ingest=20261221T051723Z/` | 393 probe responses + `_manifest.jsonl` + `crosscheck.json` | 125 MB | 394 | Evidence |
| `raw/sec_companyfacts/ingest=20261222T230418Z/` | SEC XBRL company facts for the restatement check | 13 MB | — | Evidence |
| `quarantine/us_eod/source={yahoo,nasdaq}/` | Raw US responses, `_manifest.json`, `_validation_report.json`, `_promote_log.json` | 134 MB | 195 | Live |
| `quarantine/fmp/dataset=<name>/ingest_date=<date>/` | `responses/<hash>.{json,csv}.gz`, `_manifest.jsonl`, `_runs.jsonl`, `_summary.json`, `_gate_report.{json,md}`; 26 dataset directories | 465 MB | — | Live |
| `quarantine/fmp-trials/<NAME>/` | Verification pulls (E05-S1), never promotable | 1.8 MB | — | Evidence |
| `lake/ohlcv/market=NSE/segment=EQ/symbol=*/interval={1d,1m,5m,15m}/year=*/part-0.parquet` | Legacy NSE lake, 3,710 symbols, 2016-01-01 → 2026-09-30 | 777 MB (all ohlcv) | 22,748 | Live (NSE books) |
| `lake/ohlcv/market=NSE/segment=INDICES/symbol={NIFTY50,INDIAVIX}/interval=1d/` | Index daily bars 2020 → 2025-12-31 | small | — | Live (qe.ai) |
| `lake/ohlcv/market=US/segment=EQ/` | 97 symbols 2005-01-03 → 2026-07-09; `adj_close` | 48 MB | 2,100 | Live (RPLITE) |
| `lake/options/underlying=NIFTY/date=*/` | NIFTY option chains 2022-06-01 → 2025-06-30 | 38 MB | 760 | Live (closed track) |
| `lake/futures/underlying={NIFTY,BANKNIFTY}/` | Futures | 9.7 MB | 1,520 | Live (closed track) |
| `lake/reference/instruments/build={4c8ded2a2ffbda52,b282c18839900634,eb4f63ce5c8022df}/` | Instrument master builds (own evidence; FMP-enriched; US extension) | part of 10 MB | 3 | Built |
| `lake/reference/{fmp_profiles,fmp_delisted,fmp_symbol_changes,fmp_sp500_current}/build=*/` | FMP provider views | — | — | Built |
| `lake/reference/index_membership/dataset=sp500_constituent_history/build=*/` | S&P 500 spells (1,773) | — | — | Built |
| `lake/reference/corporate_actions/dataset={splits,dividends,splits_in,dividends_in}/build=*/market=*/` | Schema 2 actions (US PROMOTED, IN RESEARCH_ONLY) | — | — | Built |
| `lake/reference/earnings_events/dataset=earnings/build=*/` | 101,641 US earnings rows | — | — | Built |
| `lake/fundamentals/dataset={income_statement,balance_sheet_statement,cash_flow_statement,*_in}/build=*/market=*/statement=*/freq=*/symbol=*/part-0.parquet` | US and Indian statements | 300 MB | 9,201 | Built (not backtest-eligible) |
| `lake/_snapshots/ds-*.json` | 35 snapshot manifests | — | 35 | Live |
| `lake_v2/nse-cal-v1/ohlcv/…` + `_calendar/{nse-session-v1.json,quarantine.jsonl,build_manifest.json}` + `_snapshots/ds-55f743b2f32a4243.json` | Corrected NSE lake, 3,437 symbols, 2019-08-23 → 2026-09-30, 1,729 sessions | 328 MB | 17,272 | Live (qe.ai) |
| `lake_v2/us-fmp-v1/builds/build=<id>/ohlcv/…` | FMP US prices root | — | 0 | Designed; gate FAIL, not created |
| `lake_archive/pre-refresh-20261001/`, `lake_archive/us_restore_2026-12-22/` | Archived files before refresh and restore | 51 MB | — | Evidence |
| `reference/symbol_map/equity_l.csv` | NSE equity master, 2,392 rows, current only | — | 1 | Live |
| `reference/us_universe.json` | 3 symbols (stale by design; hash recorded by the instrument master) | — | 1 | Live |
| `paper_book/*_state.json` | qe book state bound to config hash | — | 6 | Live |
| `ai_corpus/curated/announcements.jsonl` | 307 screened announcements, 22 symbols | 0.2 MB | 1 | Live |
| `ai_cache/` | LLM response cache | — | — | Live |

### 2.2 Governance (in git)

| Path | Contents |
|---|---|
| `governance/calendars/nse-session-v1.json` | Adopted NSE session calendar (2,596 entries; digest `6c8f9f4e…`) |
| `governance/calendars/nse-session-v2.json` | Built, unadopted (33 changes; digest `fbddb67f…`) |
| `governance/corporate_actions/nse-ca-v1.json` | Adopted detector ledger (249 events; detector `ca_detect/1`) |
| `governance/corporate_actions/nse-ca-v2.json` | Built, unadopted (detector `ca_detect/2`) |
| `governance/providers/fmp-datasets.toml` | Human approval registry; 17 entries (16 promotable, `profile` QUARANTINED) |
| `governance/providers/fmp-usage.jsonl` | Append-only usage ledger, 27,556 lines through 2026-12-23 |
| `governance/experiment-registry.jsonl` | Pre-registered experiment ledger (2 entries) |
| `governance/research-eliminated-families.yaml` | Settled research families (read by `qe.ai hypothesize`) |
| `governance/live-gate/` | Live-gate evidence artifacts (README only; tokens gitignored) |
| `governance/{naming_conventions,file_structure,done_definition}.md` | Engineering conventions |

### 2.3 Cloud-defined stores (Terraform; deployment unverified)

| Module | Resources |
|---|---|
| `infra/terraform/modules/dynamodb` | 13 tables: `orders` (4 GSIs), `positions`, `latest-prices` (TTL), `risk-state`, `sessions` (TTL), `candle-cache` (GSI, TTL), `strategy-config`, `strategy-state` (TTL), `signal-inbox` (TTL), `signal-outbox` (GSI, TTL), plus `features`, `regime-log`, `strategy-recommendations` per `system_design.md`; autoscaling policies |
| `infra/terraform/modules/dynamodb_backtest` | `qe-bt-runs` (3 GSIs), `qe-bt-checkpoints`, `qe-bt-datasets` |
| `infra/terraform/modules/s3` | `{project}-{env}-{tick-data,ohlcv-data,trading-logs,backtest-results,model-artifacts}` with lifecycle and versioning |
| `infra/terraform/modules/s3_backtest` | `quantembrace-backtest-data`, `quantembrace-backtest-results` |
| `infra/terraform/modules/kafka` | MSK Serverless cluster and IAM |
| `infra/terraform/environments/{dev,staging,prod,backtest}` | Environment wiring (`backtest.tfplan` present) |

---

## 3. Ingestion inventory

| Tool | Provider | Writes | Incremental rule | Known traps |
|---|---|---|---|---|
| `scripts/backtest/download_bhavcopy.py` | NSE archives | `raw/bhavcopy`, `lake/ohlcv/market=NSE/segment=EQ/…/interval=1d` | Skip if file exists anywhere under base; normalise rewrites whole year partitions | Default `--end 2025-12-31`; 404 vs failure indistinguishable; holiday files served stale; `isin=None`; `&`→`_` |
| `scripts/backtest/build_corrected_lake.py` (`qe/data/session_ingest.py`) | raw Bhavcopy | `lake_v2/<name>/`, calendar copy, quarantine ledger, snapshot | New root only; refuses non-empty target | EQ only; INDICES not copied |
| `scripts/backtest/build_nse_calendar_v2.py` | v1 calendar + local evidence | `governance/calendars/nse-session-v2.json` | New version only | Not adopted |
| `scripts/backtest/download_us_eod.py` | Yahoo (curl_cffi), Nasdaq | `quarantine/us_eod`, `lake/ohlcv/market=US`, snapshot, `reference/us_universe.json` | Merge per year partition (since 2026-12-22); skip download if raw exists unless `--refresh` | Earlier overwrite bug; Nasdaq verifier timeouts |
| `scripts/backtest/fetch_zerodha_intraday.py` | Zerodha historical (3 req/s) | `lake/ohlcv/…/interval=1m|5m|15m`, `raw/zerodha_intraday/_manifest.json` | Skip existing symbol/interval/year unless `--force` | Needs same-day token; ~3-year depth |
| `scripts/backtest/fetch_zerodha_indices.py`, `kite_fetch_with_token.py` | Zerodha | `segment=INDICES` | Skip existing year partition unless `--force` | Wrapper defaults `--end 2025-12-31` and runs a study |
| `scripts/backtest/download_fo_bhavcopy.py`, `download_fo_futures.py` | NSE F&O archives | `lake/options`, `lake/futures` | By file presence | Legacy and UDiFF formats |
| `scripts/backtest/download_nse_announcements.py` → `python -m qe.ai corpus ingest` | NSE announcements API | `raw/nse_announcements/ingest=`, `ai_corpus/curated/announcements.jsonl` | Dedupe by `doc_id` | Market-wide query returns almost nothing; no document versioning |
| `scripts/backtest/fetch_earnings_calendar.py` | NSE | — | — | No output on disk (NSE API 404s per ecosystem report) |
| `scripts/backtest/fmp_ingest.py` (`services/backtesting/providers/`) | FMP | `quarantine/fmp/…`, `governance/providers/fmp-usage.jsonl`; `promote` → `lake/<table>/build=`; `snapshot` → `_snapshots` | Request-hash checkpoint; lock file; per-job caps; trailing-30-day ceiling (75 GB) | 429 stops; bulk endpoints need 300 s spacing; approval is per ingest |
| `scripts/backtest/fmp_build_all.py` | promoted FMP ingests | All approved builds in dependency order; dress rehearsals in a scratch root | Existing build → `already existed` | Refuses rehearsal registries against the real lake |
| `scripts/backtest/build_instrument_master.py` | lake directory names, `equity_l.csv`, `us_universe.json`, promoted `fmp_profiles` | `lake/reference/instruments/build=` | Same inputs → same id | Validity to the year only |
| `scripts/backtest/sec_restatement_check.py` | SEC EDGAR | `raw/sec_companyfacts`, evidence docs | One-off | 60 requests, 203 MB |
| `scripts/backtest/fmp_backup.py` | local | `<dest>/quantembrace-fmp-backup/` write-once | Hash-skip; versions for growing files | Refuses iCloud destinations |
| v1 `services/data_ingestion/service.py` | Zerodha WebSocket, Alpaca WebSocket, Kite `historical_data` | Kafka `ticks.*`; DynamoDB `latest-prices`, `candle-cache`, `features`; S3 ticks JSONL and features parquet | Streaming | Frozen |

---

## 4. Validation, quality and reconciliation inventory

| Tool | Scope | Output |
|---|---|---|
| `services/backtesting/providers/validate.py` + `fmp/checks.py` | Integrity, completeness (paging replay), last run, schema, content (symbol matches request, duplicate dates, OHLC sanity, split ratio) per FMP ingest | `_gate_report.{json,md}` deterministic; SHA-256 pinned by approvals |
| `services/backtesting/data_quality.py` | 12 checks over canonical candle frames (IST) | `QualityResult`, markdown |
| `scripts/backtest/lake_quality_scan.py` | Every daily file of three roots; non-session bars, stale dates, PREV_CLOSE continuity, coverage, snapshot verification | `docs/fmp/evidence/E03-S1-lake-quality-scan.{md,json}` |
| `scripts/backtest/nse_calendar_investigation.py` | 2019 gap and mismatch dates | `E03-S2-*` |
| `scripts/backtest/fmp_price_gate.py` | US FMP prices vs Yahoo lake, NYSE closed days, delisted end dates | `E10-S1-us-price-gate.{md,json}` (FAIL) |
| `scripts/backtest/fmp_nse_crosscheck.py` | FMP `eod-bulk` vs Bhavcopy lake | `E10-S2-nse-eod-crosscheck.{md,json}` (DISAGREES) |
| `scripts/backtest/reconcile_corporate_actions.py` | FMP actions vs ledger | `E12-S3-reconciliation*.{md,json}` (FAIL) |
| `scripts/backtest/fmp_disagreement_report.py` | Standing roll-up of the above | `E14-S2-provider-disagreement.md` |
| `scripts/backtest/compare_fundamentals_pulls.py` | Re-pull revision comparison | due ~2027-01-20 |
| `scripts/backtest/validate_s3_nse_history.py` | Lab validator over local or S3 | `reports/data-quality/` |
| `qe/data/snapshot.py verify_snapshot`, `qe/data/pinned_build.py` | Re-hash pinned files; refuse mismatch | runtime |
| `qe/data/session_calendar.py` | Fail closed on UNVERIFIED/UNKNOWN dates | runtime |
| `services/backtesting/eviction.py` | iCloud `dataless` pre-flight | runtime |
| `tests/backtest/`, `tests/qe/` | 200 test files repo-wide; parity tests between research and engine loaders | CI `test-qe` job |

---

## 5. Reader and access inventory

| Reader | Module | Fails closed on |
|---|---|---|
| `OhlcvLake` | `qe/data/lake.py` | Symbol with no files in range |
| `resolve_panel_files`, `load_panel(tz)` | `qe/data/panel.py` | No files for the segment |
| `LiveLakeFeed` | `qe/data/feed.py` | Unregistered market; missing reference symbol |
| `open_pinned_build`, `PinnedBuild.read_parquet` | `qe/data/pinned_build.py` | Snapshot id mismatch; more than one build; modified bytes; evicted files |
| `Fundamentals` | `qe/data/fundamentals.py` | Ineligible build without `research_only`; ESTIMATED/NONE without opt-in; naive datetimes |
| `IndexUniverse` | `qe/data/universe.py` | Membership mapped with another instruments build; unknown-start choice not given |
| `SessionCalendar` | `qe/data/session_calendar.py` | Digest mismatch; uncertain date |
| `verify_pinned_source`, `load_ledger_or_refuse` | `qe/ai/tools/datasource.py` | Any mismatch between config, snapshot, calendar, ledger |
| `Corpus.visible(cutoff)` | `qe/ai/corpus/store.py` | Documents after cutoff never returned |
| `FundamentalsLoader`, `USUniverse`, `AnnouncementDates` | `services/backtesting/{fundamentals_loader,us_universe,announcement_dates}.py` | Build record mismatch; ineligible builds |
| `read_table` | `services/backtesting/reference_tables.py` | Unknown column; other schema version; modified build |
| `DataCatalog`, `load_candles` | `services/backtesting/{s3_data_catalog,data_loader}.py` | Quarantined source for engine use |
| `FeatureReader` | `services/shared/features/feature_reader.py` | Stale by interval; `schema_version != 1` → None |

---

## 6. Consumer inventory

| Consumer | Reads | Pin |
|---|---|---|
| NSE delivery and momentum books (`qe study`, `qe paper`) | `backtest-data/lake` NSE EQ 1d | `configs/qe_delivery_book*.yaml`, `qe_momentum_book*.yaml` (`lake_root`), snapshot per run |
| US RPLITE book (not activated) | `backtest-data/lake` US EQ 1d (SPY, TLT, GLD) | `configs/qe_us_rplite_book*.yaml` |
| `qe.ai research|fuse|shadow|post-trade` | `lake_v2/nse-cal-v1` snapshot `ds-55f743b2f32a4243`, calendar v1, ledger v1, INDIAVIX, corpus | `configs/qe_ai_research*.yaml` (`data_source`, `corporate_actions: v1`) |
| Walk-forward (`qe/research/walkforward.py`) | lake panels | `configs/qe_delivery_walkforward.yaml` |
| Forward gates (`scripts/paper/check_forward_gate.py`, `check_us_forward_gate.py`) | `reports/qe/*/summary.json`, v1 replay | — |
| Study scripts (`scripts/backtest/run_*.py`) | legacy lake, options, futures, indices | — |
| LEAN export (`export_lake_to_lean.py`) | US lake | snapshot `ds-b9b110ac58d57cae` |
| Instrument master and curators | directory names, masters, promoted builds | build ids |
| v1 services (frozen) | Kafka, DynamoDB, S3 | — |

---

## 7. Scheduling, monitoring, operations

| Concern | What exists | Gap |
|---|---|---|
| Scheduling | Operator runbooks (`docs/runbooks/qe-operator-runbook.md`, `fmp-ingestion-runbook.md`); `fmp_ingest.py refresh-plan` computes due work | No scheduler; cadence stalled since 2026-07-15 |
| Freshness | qe freshness guard on prices (`qe.ai` refuses stale `as_of`); `LiveLakeFeed.latest_date` | VIX and news staleness are manual (`data-refresh-preflight.md` §7) |
| Monitoring | qe journal readers (`qe report`); FMP `usage`; disagreement report; v1 CloudWatch and `monitoring_agent` (frozen) | No alerting for the research plane |
| Backup | `fmp_backup.py` (raw FMP, ledger, registry); iCloud sync; git | No backup for the lake roots beyond iCloud; no restore command |
| Hygiene | `docs/architecture/icloud-cleanup-plan.md` | 97 `* 2.*` duplicates untracked; one breaks a security test |

---

## 8. Dependencies that matter to a data platform

From `services/requirements.txt`, `requirements-dev.txt`, `requirements-ai.txt`: pandas, pyarrow, numpy, pydantic, PyYAML, boto3/botocore/aiobotocore, confluent-kafka, kiteconnect, alpaca-py, fastapi, aiohttp, structlog, scikit-learn, joblib, pytest, hypothesis, moto; optional `anthropic[bedrock]`. Used by scripts but not listed: `requests`, `curl_cffi` (Yahoo), `exchange_calendars` (quality scan, calendar v2). Not present anywhere in code: DuckDB, Polars, Iceberg, SQLAlchemy, psycopg, redis.
