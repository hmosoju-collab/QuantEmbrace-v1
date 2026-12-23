# QuantEmbrace — Centralized Market Data Platform: Architecture Discovery and Research Handoff

_Discovery date: 2026-12-23 · Repository branch `feature/hybrid-ai-research` · Status: discovery record, nothing implemented, no application code modified._

**Who this is for.** The architect of the new, independent Market Data Ingestion and Distribution Platform, who will read this next to the equivalent handoff from AI Equity Intelligence (AEI) and the platform requirements. It is written so that person does not need to re-read this repository to design the platform.

**How to read it.** Every statement is one of three kinds, and the kind is marked where it matters:

- **FACT** — observed in code, data on disk, or a document in this repository, with the path cited.
- **PRIOR DECISION** — a recorded Architecture Decision Record (ADR) or operator decision; cited by number.
- **RECOMMENDATION** — this document's own view; never stated as if it were already decided.

Companion documents written in the same discovery (all under `docs/architecture/`):

| Document | Purpose |
|---|---|
| `QUANTEMBRACE_DATA_ARCHITECTURE_INVENTORY.md` | Concise inventory of backend, lake, ingestion, storage, cache and consumer components with paths |
| `QUANTEMBRACE_DATA_CONTRACT_CATALOG.md` | Every schema, model, provider mapping and integration boundary, column by column |
| `QUANTEMBRACE_RESEARCH_PRESERVATION_INDEX.md` | Index of research and design artifacts the architect should read before new research |
| `CENTRALIZED_PLATFORM_DISCOVERY_GAPS.md` | The open questions the architect must settle |

---

## Section 1 — Executive Architecture Summary

### 1.1 What QuantEmbrace is today

QuantEmbrace is a single-operator Indian and US equities research and paper-trading platform. It holds two systems in one repository that share almost nothing at runtime (FACT: `docs/fmp/01-existing-architecture.md`, `docs/architecture/current-state.md`):

| Plane | Location | Status | What it does |
|---|---|---|---|
| v1 intraday trading stack | `services/` (data_ingestion, strategy_engine, ai_engine, risk_engine, execution_engine, alpha_engine, monitoring_agent, shared) | **Frozen fallback** (ADR-037/038). Its intraday strategies are retired (ADR-033/034). Runs only on explicit operator request | Kafka microservices: Zerodha and Alpaca WebSockets → ticks → signals → risk → broker. State in DynamoDB; ticks archived to S3 |
| v2 research and positional-paper engine `qe` | `qe/` | **Primary path** (ADR-037, cutover ADR-038) | One deterministic process, three clocks (backtest, paper, blocked live), content-hashed config, append-only journal. Reads a local Parquet lake. Monthly rebalance factor books |
| Research-plane library code | `services/backtesting/` | Active; never imported by `qe` | Lake ingestion, data quality, the FMP provider pipeline, instrument master, point-in-time loaders, the dormant AWS lab components |
| Advisory AI layer | `qe/ai/` | Active, offline, weight 0 (ADR-043) | Research agents over point-in-time evidence; never imported by the engine |

There is no frontend, no web UI, no relational database, no Redis, no scheduler and no object store service in the repository. Analytical processing is pandas and pyarrow; DuckDB, Polars and Iceberg appear in design documents only (FACT: `services/requirements.txt`; `grep` for `duckdb`, `iceberg` in `qe/`, `services/`, `scripts/` returns nothing).

### 1.2 The data estate that matters to the new platform

The asset the centralized platform must not lose is the local Parquet lake under `backtest-data/` and the governance artifacts that make it reproducible:

- **Indian daily equities** from the official NSE Bhavcopy, 2016 to 2026-09-30, in two roots (a legacy root with known holiday-row defects, and a calendar-corrected root from 2019-08-23), unadjusted prices with delivery data, 3,710 and 3,437 symbols respectively.
- **US daily equities and ETFs**, 97 symbols from 2005, Yahoo primary with Nasdaq verifier, split-adjusted close plus total-return `adj_close`.
- **Indian intraday bars** (1m/5m/15m) and **indices** from Zerodha; **NIFTY options and futures** chains from the NSE F&O Bhavcopy, 2022-06 to 2025-06.
- **FMP-derived reference, corporate-action, earnings and fundamentals tables**, promoted 2026-12-22 under a human-approved gate, none backtest-eligible yet.
- **Governance files**: versioned NSE session calendars (v1 adopted, v2 built), versioned corporate-action ledgers (v1 adopted, v2 built), content-hashed data snapshots (36 manifests), the FMP dataset approval registry and usage ledger, and an experiment registry.

Everything above is file-based, local to one Mac, and sits inside an iCloud-synced folder, which is the platform's most frequent operational failure (file eviction). The layout is already the S3 key layout the AWS data-lake contract specifies, so moving bytes to object storage is a copy, not a redesign (FACT: `docs/backtesting/aws-data-lake-contract.md` §4; `docs/fmp/07-target-data-architecture.md` §6).

### 1.3 Why this matters for the centralized platform

QuantEmbrace has already done most of the hard design work a market-data platform needs, and has recorded the reasoning:

1. **Point-in-time correctness is built, not aspirational.** `available_at` with a quality tier on every fundamentals row, revisions as rows, raw responses never deleted, an SEC EDGAR restatement check that found FMP serving restated values under original filing dates (ADR-050, ADR-055 addendum 2).
2. **Provider trust is per dataset, decided by a person.** LOW trust by default, quarantine before lake, a TOML registry that code reads and never writes, an approval that pins one gate report by SHA-256 (ADR-046).
3. **Reproducibility is mechanical.** A run names a snapshot id; the id is a content hash of the exact files read; the engine refuses a manifest that does not hash to its id (ADR-055 addendum 2).
4. **Provider precedence is recorded per dataset**, with FMP as cross-check only for Indian prices and primary for US reference data (ADR-045).
5. **Identity is ISIN plus venue with validity dates**, built from the platform's own evidence first and enriched from a provider second (ADR-049).

The centralized platform should treat these as the starting contract, extend them to a second consumer (AEI), and change them only deliberately.

### 1.4 The three things the architect must reconcile

1. **File-based, service-free versus AEI's stack.** QuantEmbrace decided against PostgreSQL, MinIO and a scheduler for its own needs (ADR-047). AEI runs SQLite and Airflow (FACT: `docs/architecture/ecosystem-integration-report-2026-12.md` §2.1). The platform will need one answer.
2. **Two notions of knowledge time.** QuantEmbrace uses `available_at` (session open after a base date, five quality tiers) in the lake and `knowledge_ts` in the AI corpus and the proposed Research Signal Exchange. AEI's point-in-time model is design-only. These must become one canonical contract.
3. **Identity.** QuantEmbrace's `instrument_id` is `<ISIN>@<venue>` or `<venue>:<symbol>@<first_seen>`; AEI is ticker-keyed and US-only. A shared security master must absorb both.

---

## Section 2 — Repository and System Inventory

### 2.1 Top-level layout (FACT)

| Path | What it holds | Relevance to the platform |
|---|---|---|
| `CLAUDE.md` | Project rules, session protocol, safety invariants, operator commands | Governance invariants to preserve |
| `architecture/` | `system_design.md` (canonical v1 design), `data-platform-north-star.md` (20-year vision), `re-architecture-2026-07.md` (qe design), `decisions.md`, diagrams | Design history |
| `memory/` | `decisions.md` (ADR-001 … ADR-055), `open_tasks.md`, `patterns.md`, `anti_patterns.md` | The decision log |
| `docs/fmp/` | 14 numbered FMP design docs, evidence directory, backlog CSV | The FMP research to preserve |
| `docs/backtesting/` | AWS lab specs, data-lake contract, no-lookahead rules, procurement memo, study reports | Lake design canon |
| `docs/architecture/` | Hybrid AI docs, calendar and corporate-action reports, data-refresh audit, ecosystem integration report | Data-plane engineering records |
| `docs/strategy/`, `docs/research/`, `docs/live-readiness/`, `docs/runbooks/`, `docs/operations/` | Strategy research, AI research reports, live-readiness audits, runbooks | Research preservation |
| `qe/` | The v2 engine: `config.py`, `journal.py`, `clock.py`, `data/`, `engine/`, `strategy/`, `risk.py`, `execution.py`, `live_gate.py`, `killswitch.py`, `research/`, `ai/` | Primary consumer of the lake |
| `services/backtesting/` | `providers/` (FMP pipeline), `instrument_master.py`, `instrument_us.py`, `instrument_resolver.py`, `reference_tables.py`, `pit.py`, `fundamentals_loader.py`, `us_universe.py`, `announcement_dates.py`, `eviction.py`, `data_loader.py`, `data_quality.py`, `s3_data_catalog.py`, `ingestion.py`, lab engine modules | Reusable ingestion and contract code |
| `services/` (other) | v1 microservices and `shared/` (models, events, universe, features, aws clients, kafka) | Streaming contracts; frozen |
| `scripts/backtest/` | Downloaders (`download_bhavcopy.py`, `download_us_eod.py`, `download_fo_bhavcopy.py`, `download_fo_futures.py`, `fetch_zerodha_intraday.py`, `fetch_zerodha_indices.py`, `download_nse_announcements.py`, `fetch_earnings_calendar.py`), FMP CLIs (`fmp_ingest.py`, `fmp_build_all.py`, `fmp_price_gate.py`, `fmp_nse_crosscheck.py`, `fmp_disagreement_report.py`, `fmp_backup.py`, `probe_fmp_api.py`), lake tools (`build_corrected_lake.py`, `build_nse_calendar_v2.py`, `build_instrument_master.py`, `lake_quality_scan.py`, `detect_corporate_actions.py`, `reconcile_corporate_actions.py`, `sec_restatement_check.py`, `export_lake_to_lean.py`), 25+ study scripts | Acquisition and validation tooling |
| `scripts/paper/` | `check_forward_gate.py`, `check_us_forward_gate.py`, `replay_delivery_book_forward.py`, `run_delivery_paper_book.py` | v1 cadence scripts kept as parity anchors |
| `configs/` | `qe_*.yaml` run configs, `qe_ai_*.yaml`, universe and risk YAML for v1 | Consumer pins (lake root, snapshot) |
| `governance/` | `calendars/nse-session-v{1,2}.json`, `corporate_actions/nse-ca-v{1,2}.json`, `providers/fmp-datasets.toml`, `providers/fmp-usage.jsonl`, `experiment-registry.jsonl`, `research-eliminated-families.yaml`, `live-gate/`, naming and file-structure conventions, definition of done | Versioned data decisions |
| `backtest-data/` (gitignored) | The lake: `raw/`, `quarantine/`, `lake/`, `lake_v2/`, `lake_archive/`, `reference/`, `paper_book/`, `ai_corpus/`, `ai_cache/` | The data estate |
| `journals/` (gitignored), `reports/` (gitignored) | qe session journals (24 files, last paper 2026-07-15) and generated reports | Provenance records |
| `infra/terraform/` | Modules: `vpc`, `ec2_services`, `kafka`, `dynamodb`, `s3`, `monitoring`, plus `*_backtest` modules; environments `dev`, `staging`, `prod`, `backtest` | AWS design; deployment status unverified (§6.6) |
| `docker-compose.yml`, `Makefile` | Local v1 stack (Redpanda, LocalStack, setup, 7 services); Makefile has no `qe` targets | Local runtime |
| `.github/workflows/` | `ci.yml` (lint, unit tests with LocalStack, `test-qe`, Terraform validate), `build.yml`, `deploy.yml` | CI |
| `tests/` | 200 test files: `tests/qe/` (engine, lake, snapshot, calendar, fundamentals, universe parity), `tests/qe/ai/`, `tests/backtest/` (providers, curators, PIT, loaders, instrument master), `tests/unit/`, `tests/integration/` | Behavioural evidence |

### 2.2 Data services and ingestion modules (FACT)

| Module | Role | Network? | Interpreter note |
|---|---|---|---|
| `scripts/backtest/download_bhavcopy.py` | NSE daily Bhavcopy: raw verbatim CSV + manifest, normalise to `lake/ohlcv/market=NSE` | Yes (NSE archives, browser-session priming) | needs pandas, pyarrow, requests |
| `qe/data/session_ingest.py` + `scripts/backtest/build_corrected_lake.py` | Source-date validation, calendar derivation, corrected lake `lake_v2/nse-cal-v1` | No | pandas |
| `scripts/backtest/download_us_eod.py` | US EOD: Yahoo primary + Nasdaq verifier → quarantine → validate → promote → snapshot | Yes (curl_cffi for Yahoo) | pandas, pyarrow |
| `scripts/backtest/fetch_zerodha_intraday.py`, `fetch_zerodha_indices.py`, `kite_fetch_with_token.py` | Zerodha `historical_data` at 3 req/s into `interval=1m|5m|15m` and `segment=INDICES` | Yes (Kite, daily token) | kiteconnect |
| `scripts/backtest/download_fo_bhavcopy.py`, `download_fo_futures.py` | NSE F&O Bhavcopy → `lake/options/underlying=NIFTY/date=`, `lake/futures/underlying=` | Yes | pandas |
| `scripts/backtest/download_nse_announcements.py` + `python -m qe.ai corpus ingest` | NSE corporate announcements → `raw/nse_announcements/ingest=` → curated `ai_corpus/curated/announcements.jsonl` | Yes (the only network step of the AI news path) | std lib |
| `services/backtesting/providers/` + `scripts/backtest/fmp_ingest.py` | FMP provider pipeline: catalog, transport, paging, budget, ledger, resumable fetch, validate, registry gate, promote, snapshot, refresh plan | Yes (FMP only, host-pinned) | **standard library only** for everything but `promote`/`snapshot` (pyarrow, `qe`) |
| `services/backtesting/providers/fmp/curators*.py` | Dataset → lake table mappings (profiles, reference, actions, earnings, fundamentals, prices) | No | |
| `services/backtesting/instrument_master.py`, `instrument_enrichment.py`, `instrument_us.py`, `instrument_resolver.py` | Security master build, FMP enrichment, US extension, symbol → id resolver | No | pyarrow for `build` |
| `services/backtesting/reference_tables.py`, `pit.py`, `fundamentals_loader.py`, `us_universe.py`, `announcement_dates.py` | Table schemas, point-in-time rules, research loaders | No | |
| `qe/data/lake.py`, `panel.py`, `snapshot.py`, `feed.py`, `session_calendar.py`, `pinned_build.py`, `fundamentals.py`, `universe.py` | Engine-side readers (fail closed, snapshot-pinned) | No | pandas, pyarrow |
| `services/backtesting/eviction.py` | iCloud eviction pre-flight (`SF_DATALESS` flag; `brctl download` per file) | No | std lib |
| `scripts/backtest/fmp_backup.py` | Write-once offline backup of raw FMP responses, ledger and registry | No | std lib |
| v1 `services/data_ingestion/` | Live ticks: `ZerodhaConnector`, `AlpacaConnector` → `TickProcessor` → `S3Writer` (JSONL by market/date/hour), `DynamoWriter` (latest-prices), `KafkaTickPublisher`; `candle_stream.py` (confirmed 1m candles at 3 req/s → DynamoDB `candle-cache`); `features/` (FeatureEngine → DynamoDB `features`, S3 parquet archive) | Yes (broker WebSockets) | frozen |

### 2.3 Databases, caches and object storage (FACT)

| Store | Technology | Owner | Contents | Status |
|---|---|---|---|---|
| Analytical lake | Local Parquet (Snappy), Hive partitions, one file per symbol-year | research plane | prices, options, futures, reference, fundamentals | Live, 1.1 GB + 328 MB |
| Raw and quarantine zones | Verbatim CSV/JSON (FMP gzip), JSONL manifests | research plane | provider bytes as received | Live, 817 MB + 600 MB |
| Governance | JSON, JSONL, TOML, YAML in git | research plane | calendars, ledgers, registry, usage, experiments | Live |
| qe state | JSON (`backtest-data/paper_book/*_state.json`), JSONL journals, flag file for kill switch | qe | book state bound to config hash | Live, stalled since 2026-07-15 |
| DynamoDB (13 tables, Terraform `modules/dynamodb`) | `orders`, `positions`, `latest-prices` (TTL 24h), `risk-state`, `sessions` (Zerodha token, TTL 48h), `candle-cache` (TTL 2h, GSI on `candle_open_time`), `strategy-config`, `strategy-state`, `features` (LATEST TTL 24h, CANDLE# TTL 7d), `regime-log`, `strategy-recommendations`, `signal-inbox`, `signal-outbox` | v1 | operational state, hot cache | Frozen; LocalStack locally |
| DynamoDB backtest (Terraform `modules/dynamodb_backtest`) | `qe-bt-runs`, `qe-bt-checkpoints`, `qe-bt-datasets` | AWS lab | run registry, checkpoints, dataset registry | Designed; clients implemented (`run_registry.py`, `checkpoint_manager.py`); tables `[PLANNED]` |
| S3 (Terraform `modules/s3`) | `{project}-{env}-tick-data`, `-ohlcv-data`, `-trading-logs`, `-backtest-results`, `-model-artifacts` with lifecycle rules (IA 30/90d, Glacier IR 90/365d, Deep Archive 365d for ticks) | v1 / lab | tick JSONL, features parquet, models | Defined in Terraform; deployment unverified |
| S3 backtest (Terraform `modules/s3_backtest`) | `quantembrace-backtest-data`, `quantembrace-backtest-results` | lab | contract §3 layout | `[PLANNED]` |
| Kafka | MSK Serverless (prod design), Redpanda (local) topics `ticks.nse`, `ticks.us`, `signals.pending`, `signals.enriched`, `signals.approved`, `orders.events`, `risk.kill-switch`, `ops.audit`, `alpha.opportunities` | v1 | streaming | Frozen |
| Relational / cache | **None.** ADR-005 rejected RDS and Redis; ADR-047 rejected PostgreSQL and MinIO for research | — | — | — |

### 2.4 APIs and interfaces (FACT)

| Interface | Where | Nature |
|---|---|---|
| `python -m qe study|paper|report|kill|lifecycle|drill` | `qe/cli.py` | Operator CLI; the only qe surface |
| `python -m qe.ai research|report|fuse|hypothesize|shadow|post-trade|dashboard|corpus|probe` | `qe/ai/cli.py` | Offline advisory CLI |
| `scripts/backtest/fmp_ingest.py datasets|plan|fetch|validate|registry|promote|snapshot|usage|refresh-plan` | FMP operator CLI | Exit codes 0/1/2 documented in `docs/runbooks/fmp-ingestion-runbook.md` |
| Health server `GET /health`, `GET /ready` | `services/shared/health/health_server.py` | Per v1 service, port 8080 |
| Kill-switch HTTP API | `services/risk_engine/api/killswitch_api.py` (aiohttp) | v1 ops |
| ai_engine inference HTTP | `services/ai_engine/inference/predictor.py` (FastAPI) | v1, not deployed in prod |
| Kafka topics | `services/shared/events/schemas.py` | v3.0 / v4.0 envelopes |
| **No** REST market-data API, **no** SQL endpoint, **no** machine-readable catalog service | — | Gap for the platform (§12) |

### 2.5 Scheduling, configuration, authentication (FACT)

- **Scheduling:** none for the research plane. Downloaders and the qe cadence are run by hand per `docs/runbooks/qe-operator-runbook.md`. FMP refresh cadences are computed by `fmp_ingest.py refresh-plan` but executed by the operator. v1 used ASG scheduled scaling (design). The cadence has not run since 2026-07-15 (QE-OPS-001 in `docs/architecture/remaining-tasks.md`).
- **Configuration:** `qe` uses frozen, content-hashed pydantic configs (`qe/config.py`, `RunConfig`, `extra="forbid"`); the hash is the session identity and any change needs a human rebind ceremony (ADR-042). FMP has `services/backtesting/providers/fmp/catalog.toml` (endpoints, paging, caps, `min_interval_s`) and `governance/providers/fmp-datasets.toml` (human approvals). v1 uses `services/shared/config/settings.py` plus `.env`; `.env.example` lists the variable names.
- **Secrets:** `FMP_PROVIDER_API_KEY` in `.env` or the environment, read only by `fetch` after the plan is printed, header auth, host pinned, redirects refused, scrubbed from any echoed body (`services/backtesting/providers/credentials.py`, `transport.py`). Zerodha tokens live in the DynamoDB `sessions` table via `ZerodhaTokenManager`; v1 broker credentials come from Secrets Manager in AWS. There is no user authentication anywhere; the platform is single-operator.
- **Two interpreters:** the FMP pipeline's `plan|fetch|validate|registry|usage|refresh-plan` run on bare `python3` (standard library); `promote`, `snapshot`, `build_instrument_master.py build` need `~/.pyenv/versions/3.11.8/bin/python` for pyarrow and `qe` (FACT: runbook §2).

### 2.6 Engineering harness (FACT)

| Element | Path | Notes |
|---|---|---|
| Project instructions | `CLAUDE.md` (root) | Session protocol, safety rules, FMP rules, paper-trading protocol |
| Claude Code agents | `.claude/agents/*.md` (9: `aws-backtest-architect`, `data-quality-agent`, `s3-data-lake-agent`, `replay-engine-agent`, `metrics-reporting-agent`, `model-dataset-agent`, `genai-analyst-agent`, `safety-review-agent`, `tee-exit-agent`); `.claude/agents/kfc/` spec-workflow agents | Lab-scoped; several read-only |
| Role agents | `agents/*.yaml` (7: chief_architect, data_engineer, execution_engineer, infra_engineer, ml_engineer, quant_engineer, risk_manager) | YAML role definitions |
| Skills | `.claude/skills/` (aws-nse-data-lake, backtest-replay-engine, bedrock-backtest-analysis, model-training-dataset, s3-parquet-data-quality, tee-mis-simulation, walk-forward-validation) | |
| Commands | `.claude/commands/` (14 `aws_bt_*` phase commands incl. read-only `aws_bt_discovery.md`, `start_paper_trading.md`) | |
| Hooks and rules | `hooks/*.yaml` (14, e.g. `paper_live_broker_isolation`, `no_hardcoded_secrets`, `prefer_refactor_over_rewrite`), `rules/*.yaml`, `scripts/hooks/*.sh`, `.claude/settings.json` (PostToolUse doc reminder) | |
| Conventions | `governance/naming_conventions.md`, `governance/file_structure.md`, `governance/done_definition.md` | |
| Steering | `.kiro/steering/{product,structure,tech}.md`; `.claude/settings/kfc-settings.json` (specs dir empty) | |
| Task tracking | `memory/open_tasks.md`, `docs/architecture/remaining-tasks.md`, `docs/fmp/14-implementation-roadmap.md` + `docs/fmp/backlog/fmp-backlog.csv`. **No Plane CE configuration exists** (grep of `plane` finds only prose mentions). Notion is referenced in session-close prose, not as a configured integration | |
| Hygiene debt | 97 untracked iCloud `* 2.*` duplicate files (QE-HYG-001; `docs/architecture/icloud-cleanup-plan.md`); one breaks the AI import-boundary test | |

---

## Section 3 — Existing Data Lake Architecture

### 3.1 Physical layout (FACT, measured 2026-12-23)

```
backtest-data/                                   gitignored; inside an iCloud-synced folder
├── raw/                                         verbatim provider bytes + manifests (817 MB)
│   ├── bhavcopy/ingest_date={2026-06-14,06-15,07-08,07-15,10-01}/sec_bhavdata_full_DDMMYYYY.csv + _manifest.json
│   ├── fo_bhavcopy/  fo_futures/  zerodha_indices/  zerodha_intraday/   (manifests)
│   ├── nse_announcements/ingest=<UTC>/announcements.jsonl
│   ├── fmp_probe/ingest=20261221T051723Z/                               393 responses, 125 MB
│   └── sec_companyfacts/ingest=20261222T230418Z/                        SEC XBRL (13 MB)
├── quarantine/                                  LOW-trust landing (600 MB)
│   ├── us_eod/source=yahoo|nasdaq/{SYM}.json + _manifest.json + _validation_report.json + _promote_log.json
│   ├── fmp/dataset=<name>/ingest_date=<YYYY-MM-DD>/responses/<hash>.json.gz|.csv.gz + _manifest.jsonl + _runs.jsonl + _summary.json + _gate_report.{json,md}
│   └── fmp-trials/<NAME>/...                    verification pulls, never promotable
├── lake/                                        curated, engine-readable (1.1 GB)
│   ├── ohlcv/market=NSE/segment=EQ/symbol={SYM}/interval={1d,1m,5m,15m}/year={Y}/part-0.parquet    22,748 files
│   ├── ohlcv/market=NSE/segment=INDICES/symbol={NIFTY50,INDIAVIX}/interval=1d/year=...
│   ├── ohlcv/market=US/segment=EQ/symbol={SYM}/interval=1d/year=...                                2,100 files
│   ├── options/underlying=NIFTY/date=...        760 files · futures/underlying={NIFTY,BANKNIFTY}/   1,520 files
│   ├── reference/instruments/build={4c8ded2a…,b282c188…,eb4f63ce…}/part-0.parquet + _build.json
│   ├── reference/fmp_profiles/ fmp_delisted/ fmp_symbol_changes/ fmp_sp500_current/   (build=…)
│   ├── reference/index_membership/dataset=sp500_constituent_history/build=…
│   ├── reference/corporate_actions/dataset={splits,dividends,splits_in,dividends_in}/build=…/market=…/part-0.parquet
│   ├── reference/earnings_events/dataset=earnings/build=…
│   ├── fundamentals/dataset={income_statement,balance_sheet_statement,cash_flow_statement,*_in}/build=…/market=…/statement=…/freq=…/symbol=…/part-0.parquet   9,201 files, 300 MB
│   └── _snapshots/ds-<16hex>.json               35 manifests
├── lake_v2/nse-cal-v1/                          corrected NSE lake (328 MB, 17,272 files)
│   ├── ohlcv/market=NSE/segment=EQ/...          2019-08-23 → 2026-09-30
│   ├── _calendar/{nse-session-v1.json, quarantine.jsonl, build_manifest.json}
│   └── _snapshots/ds-55f743b2f32a4243.json
├── lake_v2/us-fmp-v1/                           DESIGNED (ADR-051); not created — gate FAIL (E10-S1)
├── lake_archive/{pre-refresh-20261001, us_restore_2026-12-22}/
├── reference/symbol_map/equity_l.csv (2,392 rows) · reference/us_universe.json (3 symbols; see §3.7)
├── paper_book/*_state.json                      qe book state (last rebalance 2026-07-15)
├── ai_corpus/curated/announcements.jsonl        screened NSE announcements (307 docs, 22 symbols)
└── ai_cache/                                    LLM response cache
```

Zones follow the data-lake contract (`docs/backtesting/aws-data-lake-contract.md` §4) with two additions the contract did not foresee: versioned lake roots (`lake_v2/<name>`) and `build=<id>` directories for provider-derived tables.

### 3.2 Sources and ingestion mechanics (FACT)

| Dataset | Source and tool | Mechanism | Idempotency | Known behaviour |
|---|---|---|---|---|
| NSE EQ daily | `nsearchives.nseindia.com/products/content/sec_bhavdata_full_DDMMYYYY.csv` (2019+), legacy `cm…bhav.csv.zip` (2016–2018); `download_bhavcopy.py` | Weekday loop; raw verbatim with SHA-256; normalise parses EQ series only to canonical Parquet, timestamp 15:30 IST | Skips a date if the file exists anywhere under `--base`; **normalise rewrites every `symbol/year` partition for each year in range from all raw CSVs of that year** | Default `--end 2025-12-31` (trap); a 404 and a transient failure both look like "skipped" (silent gaps); NSE serves the previous session's file for holidays (holiday rows in the legacy lake, F4); `isin` set to `None` on the modern path (`download_bhavcopy.py:349`); `&` and `/` written as `_` in directory names |
| NSE EQ daily, corrected | `qe/data/session_ingest.py`, `build_corrected_lake.py` | Source-date (`DATE1`) must equal requested date; date must be CONFIRMED in a versioned `SessionCalendar`; builds a **new root**, never edits | Refuses a non-empty target; rebuild reproduces the same snapshot id (`ds-55f743b2f32a4243`, proven) | 87 raw files quarantined (`_calendar/quarantine.jsonl`); EQ only; INDICES not copied |
| NSE equity master | `archives.nseindia.com/content/equities/EQUITY_L.csv` | One current file; no history | — | 2,392 rows against 3,710 lake symbols |
| US EQ daily | Yahoo v8 chart API (primary, curl_cffi impersonation) + Nasdaq chart API (verifier); `download_us_eod.py` | download → validate (returns-space cross-source agreement ≥99.5% within tolerance, coverage, gaps, OHLC sanity) → promote (PASS/WARN) → snapshot | **Fixed 2026-12-22:** promote now merges a year partition row by row (existing values win, differences logged); previously overwrote (destroyed 2026 SPY/TLT/GLD, restored byte-identical) | Split-adjusted `close` plus `adj_close` (split+dividend); 23 ETFs + 75 current mega-caps (survivorship-selected by construction) |
| NSE intraday 1m/5m/15m | Zerodha `historical_data`, 3 req/s; `fetch_zerodha_intraday.py` | Chunked by Kite's max days per interval; one file per symbol-interval-year | Skips existing partitions unless `--force` | Depth about 3 years; needs same-day Kite token; doc 02 counts 46 symbols, the lake has 229 `symbol=` directories with an `interval=1m` partition (not reconciled here) |
| NSE indices | Zerodha, `fetch_zerodha_indices.py` / `kite_fetch_with_token.py` | per year partition | Skips existing partition unless `--force` | INDIAVIX and NIFTY50 end 2025-12-31; wrapper defaults `--end 2025-12-31` and runs a study unless `--no-screen` |
| NIFTY options, NIFTY/BANKNIFTY futures | NSE F&O Bhavcopy (legacy and UDiFF formats); `download_fo_bhavcopy.py`, `download_fo_futures.py` | `lake/options/underlying=NIFTY/date=`; `lake/futures/underlying=` | by file presence | 760 trading days 2022-06-01 → 2025-06-30 |
| NSE announcements | `nseindia.com/api/corporate-announcements`; `download_nse_announcements.py` → `qe.ai corpus ingest` | raw immutable JSONL (mode `x`); curated append-only, deduped by `doc_id`; sanitise → injection screen → validate → promote/hold/reject | by `doc_id` (hash of symbol + knowledge_ts + headline) | `knowledge_ts = max(exchdisstime, an_dt)`; no document versioning; sparse (307 docs, 22 symbols) |
| FMP (26 datasets in catalog) | `financialmodelingprep.com/stable/`; `fmp_ingest.py` | plan → fetch (resumable by request hash, 5 req/s, `min_interval_s` 300 s for bulk) → validate (gate report) → human approval in TOML → promote (new `build=` only) → snapshot | Checkpoint = response file by request hash; atomic write before manifest line; lock file | 429 stops the job; no usage headers so a local ledger is the only meter; bulk endpoints 429 after one call |
| SEC EDGAR company facts | `data.sec.gov/api/xbrl/companyfacts`; `sec_restatement_check.py` | one-off check (60 requests, 203 MB) | — | Found 2.5% of FILED values are restatements under original dates |

### 3.3 Schemas (summary; full detail in `QUANTEMBRACE_DATA_CONTRACT_CATALOG.md`)

Canonical OHLCV (FACT: `download_bhavcopy.py PARQUET_SCHEMA`; `services/backtesting/data_loader.py CANONICAL_COLUMNS`; `docs/fmp/02` §4): `timestamp` (tz-aware bar close; NSE 15:30 Asia/Kolkata, US 16:00 America/New_York), `symbol`, `isin` (null on 2019+ NSE rows and all US rows), `market`, `segment`, `interval`, `open`, `high`, `low`, `close`, `volume`, `prev_close`, `delivery_qty`, `delivery_pct` (null for US), `source`, `trust_level`; US adds `adj_close`. The contract's `adj_factor` column is **not** in the lake; adjustment is computed at read time from a ledger (D8 in `docs/fmp/01`).

### 3.4 Historical coverage and quality (FACT: `docs/fmp/evidence/E03-S1-lake-quality-scan.md`, run 2026-12-22 over every daily file)

| Root | Rows | Symbols | Span | Rule-breaking rows | Material findings |
|---|---|---|---|---|---|
| `lake` NSE EQ (legacy) | 4,440,984 | 3,710 | 2016-01-01 → 2026-09-30 | none | F2: no bars 2019-01-01 → 2019-08-22 (159 sessions); F4: 80 holiday dates with 146,245 stale rows; F8: ISIN null from 2019; F7: 321k symbol-sessions missing, mostly series changes (BE/BZ not kept) |
| `lake_v2/nse-cal-v1` NSE EQ | 3,177,544 | 3,437 | 2019-08-23 → 2026-09-30 (1,729 sessions) | none | Exactly legacy minus the holiday rows (F5); 24 sessions 2019-08-26 → 09-30 missing in both roots (F3); special weekend sessions missing (F6) |
| `lake` US EQ | 515,322 | 97 | 2005-01-03 → 2026-07-09 | 1 zero-volume bar | Clean against XNYS; F9/F10 (2026 SPY/TLT/GLD truncation) fixed and restored 2026-12-22 |
| Snapshots | 20 rehashed in the scan: 10 failed, all on `year=2026` partitions rewritten in place | | | | Three US snapshots verify again after the restore; `ds-1c17970f72458cf2` (the bad run's own snapshot) no longer verifies |

The quality checks themselves live in `services/backtesting/data_quality.py` (duplicates, OHLC sanity, non-positive prices, future timestamps, timezone, market hours, missing candles, missing trading days, outlier jumps, zero volume, symbol-mapping gaps, corporate-action gaps) and are IST-only; the scan re-stamps US bars before calling them (F12).

### 3.5 Calendars and corporate actions (FACT)

- **NSE session calendar v1** (`governance/calendars/nse-session-v1.json`, schema `nse_session_calendar/1`, digest-checked on load): 2,596 dated entries 2019-08-23 → 2026-09-30; 1,729 CONFIRMED sessions, 803 CONFIRMED non-sessions, 32 UNVERIFIED, 32 UNKNOWN. Derived from NSE's own file stamps and PREV_CLOSE continuity; no authoritative NSE holiday list was consulted. `is_session` raises on UNVERIFIED or UNKNOWN (fail closed). **v2** (`nse-session-v2.json`, 33 changes, 5 weekend special sessions confirmed from NSE files) is built but no consumer reads it.
- **No US (NYSE) calendar exists in the repository.** US sessions are inferred from data; `pit.py` uses a weekday rule for US; the quality scan used the `exchange_calendars` library's XNYS and XBOM as corroboration only (FACT: `E03-S1`, `E15-S1-available-at-rules.md` §3).
- **Corporate-action ledger v1** (`governance/corporate_actions/nse-ca-v1.json`, detector `ca_detect/1`): 249 events detected from closes (228 split-or-bonus, 21 consolidation), bound to snapshot `ds-55f743b2f32a4243`. Reconciliation against FMP found it incomplete (87.8% of HIGH events). **v2** (`nse-ca-v2.json`, detector `ca_detect/2`, opening-gap and market-adjusted measures, FMP corroboration only) is built, not adopted. No dividends, demergers or rights issues are in either ledger.
- **FMP corporate actions** are in `lake/reference/corporate_actions/dataset=…` (schema 2, `action_seq`), US PROMOTED, Indian RESEARCH_ONLY.
- **Adjustment policy:** prices are stored unadjusted (NSE) or split-adjusted as delivered (US, Yahoo and FMP); research tools omit metrics whose windows span a ledger event rather than adjusting (`docs/architecture/corporate-action-flagging-2026.md`). The engine's factor books are not price-basis sensitive by construction (delivery %, turnover) except momentum, which is unadjusted today.

### 3.6 Reproducibility mechanisms (FACT)

| Mechanism | Code | Behaviour |
|---|---|---|
| Data snapshot | `qe/data/snapshot.py` | Manifest of every file a run reads with size and SHA-256; id = `ds-` + 16 hex of SHA-256 over `path:size:sha256` lines; written once; `load_manifest` recomputes the id and refuses a mismatch (engine-wide since 2026-12-22); `verify_snapshot` re-hashes files |
| Pinned build | `qe/data/pinned_build.py` | A snapshot must pin exactly one `build=<id>/` with its `_build.json`; every read re-hashes bytes; iCloud-evicted files refused up front |
| Journal | `qe/journal.py` | `SESSION_START` carries config hash, code SHA and `data_snapshot_id`; monotonic `seq` |
| Config hash | `qe/config.py` | SHA-256 of canonical JSON; a changed default moves every hash (ADR-042 lesson) |
| Build record | `providers/promote.py` `_build.json` | columns, curator version (includes resolver rules and instrument build id), content fingerprint, approval block copied from the registry, curation drop report |
| Experiment registry | `qe/research/registry.py` → `governance/experiment-registry.jsonl` | deterministic experiment id, family count as the multiple-testing denominator (2 entries) |

### 3.7 Known defects the architect inherits (FACT)

| # | Defect | Evidence |
|---|---|---|
| L1 | Legacy NSE root holds 80 holiday dates of stale rows and lacks 2019-01 → 2019-08; **the two NSE factor books still read it** (`configs/qe_delivery_book.yaml`, `qe_momentum_book.yaml`: `lake_root: backtest-data/lake`) | E03-S1 F2/F4; D3 in `docs/fmp/01` |
| L2 | ISIN null on all 2019+ NSE rows and all US rows; joins go through the instrument master | E03-S1 F8 |
| L3 | Only the EQ series is kept; stocks in BE/BZ/SM/ST series vanish for those periods | F7; E10-S2 symbol join |
| L4 | Current-year partitions are rewritten in place by the NSE refresh, so older snapshots that pin them stop verifying | F10; `docs/architecture/data-refresh-preflight.md` §2 |
| L5 | `reference/us_universe.json` holds 3 symbols after a 2026-07-14 subset run overwrote it; the instrument master records its hash, so it was deliberately left as is | `E03-S1-us-restore.md` §3; `E08-S1` |
| L6 | INDIAVIX and NIFTY50 index series end 2025-12-31 | `data-refresh-preflight.md` §4 |
| L7 | One Parquet file per symbol-year: about 49,000 files across the roots; the FMP US price curator writes one file per symbol-year too | D7 in `docs/fmp/01`; `docs/fmp/12` §8 |
| L8 | iCloud eviction stalls any reader that does not pre-flight; duplicates `* 2.*` pollute the tree | memory `icloud_lake_eviction`; `icloud-cleanup-plan.md` |
| L9 | No scheduler; the monthly cadence has not run since 2026-07-15; paper books show `last_rebalance: null` | QE-OPS-001 |
| L10 | NSE downloader cannot distinguish a holiday 404 from a transient failure; no holiday list is consulted at download time | `data-refresh-preflight.md` §2 |

---

## Section 4 — Existing Data Contracts and Canonical Models

This section summarises; `QUANTEMBRACE_DATA_CONTRACT_CATALOG.md` has every column. All contracts below are FACT unless marked.

### 4.1 Security master and identity

- **Instrument master** `lake/reference/instruments/build=<id>/part-0.parquet` (`services/backtesting/instrument_master.py`, schema 1; `instrument_us.py` extends to schema 2 by adding US rows only). Key `instrument_id` = `<ISIN>@<venue>` when an ISIN is known, else `<venue>:<symbol>@<first_seen>`; `id_basis` = ISIN or SYMBOL; `venue`, `market`, `segment`, `symbol`, `symbol_resolution`, `valid_from`, `valid_to`, `validity_precision` (YEAR from directory names; DAY for US extension rows), `first_lake_year`, `last_lake_year`, `has_year_gap`, `name`, `asset_type`, `currency`, `country`, `sector`, `industry`, `classification_asof`, `listing_date`, `delisting_date`, `provider_symbols` (JSON: `fmp`, `fmp_bse`), `sources` (JSON), `lake_dirs` (JSON per root), `schema_version`. Latest builds: `4c8ded2a2ffbda52` (own evidence), `b282c18839900634` (FMP-enriched, 3,809 rows, NSE ISIN coverage 66.4%, US 100%), `eb4f63ce5c8022df` (US extension, 5,365 rows).
- **Resolver** `services/backtesting/instrument_resolver.py`: `resolve(provider_symbol, on=date, key="fmp"|"fmp_bse", strict=False) -> instrument_id | None`; never guesses; rules versioned (`RESOLVER_RULES = "2"`); the build id and rules are part of every dependent curator version.
- **Provider identity views** (what the provider states, in our column names): `fmp_profiles` (96,779 rows, ISIN validated by format and check digit, `isin_as_given` kept), `fmp_delisted` (key `fmp_symbol`, `delisted_date`), `fmp_symbol_changes` (key `change_date`, `old_symbol`, `new_symbol`), `fmp_sp500_current`.
- **Symbol master (NSE)** `reference/symbol_map/equity_l.csv`: symbol, name, series, listing date, ISIN, face value; current only.

### 4.2 Prices

- **Daily OHLCV** canonical columns (§3.3). NSE rows are unadjusted as traded; US rows are split-adjusted with `adj_close` total return (Yahoo) or split-adjusted with `adj_close` null (FMP root, designed).
- **Intraday OHLCV** (Zerodha): same column set without delivery fields; `source=zerodha_kite`, `trust_level=HIGH`.
- **Indices**: same layout under `segment=INDICES`, volume 0.
- **Options chains**: `lake/options/underlying=NIFTY/date=<D>/…` (per-date files from F&O Bhavcopy; strikes, expiries, settle); **futures**: `lake/futures/underlying=<U>/…`. Schemas are script-defined (`download_fo_bhavcopy.py`, `download_fo_futures.py`) and were not part of the FMP design; treat as consumer-specific.
- **Live ticks (v1)**: `NormalizedTick` (`services/data_ingestion/connectors/base.py`): `symbol`, `market` (NSE|US), `last_price`, `bid`, `ask`, `volume`, `timestamp`, `broker`, `raw`, `gap_detected`; published as v3.0 `TICK` events to Kafka; S3 JSONL archive by market/date/hour; DynamoDB `latest-prices` keyed `{market}#{instrument}` with TTL 24h.
- **Candles (v1)**: `CandleData` in `candle_stream.py` → DynamoDB `candle-cache` (TTL 2h, GSI on `candle_open_time`, deterministic `trace_id`).

### 4.3 Fundamentals

`lake/fundamentals/dataset=<d>/build=<id>/market=<M>/statement=<income|balance|cashflow>/freq=<annual|quarter>/symbol=<S>/part-0.parquet` (`reference_tables.FUNDAMENTALS`, schema 1): `instrument_id`, `symbol`, `fiscal_year`, `fiscal_period`, `period_end`, `reported_currency`, `filing_date`, `accepted_at`, `available_at`, `available_at_quality` (FILED | ANNOUNCED | FIRST_SEEN | ESTIMATED | NONE), `first_seen_at`, `revision`, `values_hash` (`vh1:` + SHA-256), ten fixed line items (`revenue`, `gross_profit`, `operating_income`, `net_income`, `eps_diluted`, `total_assets`, `total_debt`, `shareholders_equity`, `operating_cash_flow`, `capex`), `extra` (JSON of remaining provider fields), provenance columns. Invariant: `available_at` is always a session open strictly after `period_end`. Rules in `services/backtesting/pit.py`; loaders `fundamentals_loader.py` (research) and `qe/data/fundamentals.py` (engine, snapshot-pinned, parity-tested, wired into nothing).

### 4.4 Corporate actions, earnings, index membership

- **Corporate actions** schema 2 (ADR-054): key (`instrument_id`, `action_type`, `ex_date`, `action_seq`); `action_type` ∈ SPLIT, BONUS, SPLIT_OR_BONUS, CONSOLIDATION, CASH_DIVIDEND, SPECIAL_DIVIDEND, DEMERGER, RIGHTS; `announcement_date`, `record_date`, `payment_date`, `ratio_numerator`, `ratio_denominator` (shares after : before), `cash_amount` (declared, not split-restated), `currency`, `price_factor`, `corroboration` (SINGLE_SOURCE | CONFIRMED_BY:<provider> | CONFLICT:<detail>), provenance.
- **Earnings events** schema 1: key (`instrument_id`, `event_date`); `eps_actual`, `eps_estimated`, `revenue_actual`, `revenue_estimated`, `currency`, `provider_last_updated`.
- **Index membership** schema 1: key (`index_id`, `member_symbol_raw`, `effective_from`); `instrument_id` nullable; `effective_to` inclusive; `announced_date`; `change_reason` (a spell with `added: not in the source` has an unknown start and every reader must choose `include_unknown_start`).
- **Detector ledgers** (`corporate_action_ledger/1`, `/2` JSON): immutable, digest-checked, bound to the snapshot they were detected on; kinds SPLIT_OR_BONUS and CONSOLIDATION only.

### 4.5 Calendars

`nse_session_calendar/1` JSON: `calendar_version`, `coverage`, `digest`, `entries[]` of `SessionInfo` (`calendar_date`, `is_session`, `session_type` REGULAR|SPECIAL|HOLIDAY, `governing_session_date`, `source`, `source_reference`, `calendar_version`, `status` CONFIRMED|UNVERIFIED|UNKNOWN, `reason_code`). A changed classification is a new version, never an edit.

### 4.6 News and documents

Raw NSE announcement record wrapper `{fetched_at, source, endpoint, record}` with NSE's verbatim JSON; curated `Document` (`qe/ai/corpus/models.py`) carries `knowledge_ts`, `fetched_at`, `ingested_at`, `raw_sha256`, `doc_id`; the corpus store returns only documents with `knowledge_ts <= cutoff` and re-screens every line on load.

### 4.7 Technical features

- v1 `FeatureSet` (`services/shared/models/feature_set.py`, schema 1): RSI-14, EMA-9/21, VWAP, ATR-14, ADX-14, MACD (line, signal, hist), `volume_ratio`, `candle_time`, `candle_count`, `computed_at`; written to DynamoDB `features` and archived to S3 parquet `features/{market}/{symbol}/{interval}/{date}.parquet`.
- qe: no stored features. Factor scores are computed in `qe/strategy/factor_book.py` from the `Panel` (close, turnover, delivery); AI evidence is computed in `qe/ai/tools/market_data.py` (close-only, Cutler RSI). `docs/architecture/remaining-tasks.md` QE-OPT-002 records the absence of a shared feature function.

### 4.8 Engine-facing contracts

- `Panel` (`qe/data/panel.py`): wide date × symbol frames `close`, `turnover` (= close × volume), `delivery` (delivery %), index normalised to the market's trading-date timezone. `Context.at(panel, pos)` is the point-in-time slice strategies see.
- `RunConfig` (`qe/config.py`): `name`, `mode` (null|sim|paper), dates, `universe` (`market`, `segment`, `symbols`), `data` (`lake_root`, `interval`), `journal_dir`, `seed_nav`, `strategy`, `risk`, gates, walk-forward.
- Journal events and `ResearchSignal` v1 / `Evidence(knowledge_ts, …)` (`qe/ai/models/`) are described in `docs/operations/observability.md` and `docs/architecture/hybrid-ai-system.md`.

### 4.9 Provider-specific assumptions baked into consumers (FACT)

| Assumption | Where | Risk for a shared platform |
|---|---|---|
| Ticker is the join key; ISIN unpopulated | every lake path, `qe/universe.py` fund filter by ticker pattern | identity drift across renames |
| NSE trading date = IST normalised; US = America/New_York (`qe/clock.py market_tz`) | `panel.py`, `feed.py`, `data_quality.py` (IST only) | any new market needs a registered tz or it fails closed |
| Daily bar timestamp is the close (15:30 IST / 16:00 NY), including early closes | lake, FMP price curator | an intraday consumer must not treat it as open |
| EQ series only for NSE | `download_bhavcopy.py` | other series invisible |
| Reference symbol per market for freshness (`RELIANCE`, `SPY`) | `qe/data/feed.py` | must exist in any new root |
| FMP symbols `.NS` / `.BO`; `symbol=` directories without suffix | curators | mapping lives in curators only |
| Yahoo `close` is split-adjusted; Bhavcopy `close` is as traded | US vs NSE roots | a cross-market "close" has two meanings |
| Weekday rule for US sessions | `pit.py` | holidays can appear as `available_at` dates (safe but cosmetic) |
| Two-decimal FMP prices | E10-S1 | returns distortion on low-priced adjusted bars |

---

## Section 5 — Existing Data Providers and Acquisition Architecture

### 5.1 Provider matrix (FACT: `docs/fmp/02` §1, `docs/fmp/04`, `docs/fmp/05`, code)

| Provider | Access and auth | Datasets | Trust and precedence (ADR-045) | Code |
|---|---|---|---|---|
| **NSE archives and site** | Public HTTP; browser-session priming and cookies; about 1 req/s | Daily EQ Bhavcopy, F&O Bhavcopy, EQUITY_L master, corporate announcements, index constituents, ASM/GSM, corporate-actions API (v1 universe feeds) | HIGH; **primary for Indian prices, calendar evidence, results-announcement dates** | `scripts/backtest/download_*.py`, `services/shared/universe/feeds/*` |
| **Zerodha Kite Connect** | API key + daily access token (expires ~07:30 IST; manual login); separate 3 req/s historical budget; 10 req/s orders | Intraday 1m/5m/15m history (~3 years), index daily history, live WebSocket ticks (v1), confirmed 1m candles (v1) | HIGH provenance, limited depth; **primary for Indian intraday and real-time** | `fetch_zerodha_intraday.py`, `fetch_zerodha_indices.py`, `services/data_ingestion/connectors/zerodha_connector.py`, `candle_stream.py`, `services/shared/zerodha/rate_limiter.py` |
| **Alpaca** | API key; IEX free feed (15-min delay) or SIP | US live trades and quotes (v1 only) | n/a; reference only (ADR-041) | `services/data_ingestion/connectors/alpaca_connector.py` |
| **Yahoo Finance** (unofficial) | None; curl_cffi browser impersonation to avoid 429 | US daily OHLCV, adjclose, dividend and split events | LOW → promoted after cross-validation; **current US price source** | `download_us_eod.py` |
| **Nasdaq website** (unofficial) | None | US daily OHLCV | LOW; verifier only | same |
| **FMP Ultimate** | `FMP_PROVIDER_API_KEY` header; host-pinned; 5 req/s self-imposed; bulk endpoints 300 s apart | 26 catalogued datasets (§5.2) | LOW until promoted per dataset; **primary for US reference, corporate actions, fundamentals, S&P 500 membership; cross-check only for NSE prices; never Indian intraday/real-time** | `services/backtesting/providers/` |
| **SEC EDGAR** | None (User-Agent) | XBRL company facts | Used once as the source of truth for the restatement check | `sec_restatement_check.py` |
| **BSE calendar / exchange_calendars** | library | XBOM, XNYS sessions | Corroboration only in scans and calendar v2; never decisive | `lake_quality_scan.py`, `build_nse_calendar_v2.py` |

### 5.2 FMP: what is known (FACT: `docs/fmp/04`, `05`, `06`, `10`, `12`)

**Subscription terms as documented, not all tested:** 3,000 calls/minute (asterisk unexplained), 150 GB per trailing 30 days, HTTP 429 over limit, "global" coverage, bulk included, WebSocket by entitlement (not tested), up to 30 years history, no usage headers, licence terms **not yet read by the operator** (ADR-053 open, story E04-S1).

**Verified by the 2026-12-21 probe (393 calls, 125 MB) and the E05-S1 follow-up (294 calls):**

- Symbol formats `.NS` and `.BO`; stated 15-minute delay for Indian exchanges, though quotes were 3–19 s old in the probe.
- EOD history capped at 5,000 rows per call; earlier history exists when windowed (IBM to 1962, RELIANCE.NS to 1994, RELIANCE.BO to 1990).
- FMP `non-split-adjusted` NSE closes are **not raw** where a demerger or rights issue occurred (RELIANCE constant 0.923 factor before 2023-07-20); `full` is split-adjusted; two-decimal rounding.
- Indian statements have **no usable publication date** (`filingDate` equals period end on 95–100% of rows); US statements have real filing dates with a median lag of 29–59 days.
- FMP `splits` matched the detector ledger 4 of 4; FMP reports bonuses as splits; demergers and rights are not exposed as events.
- Indian 1-minute depth about one year; 5-minute three to five years; US 1-minute 21 years. India VIX, NIFTY constituents history, Indian news, insider, ESG, as-reported statements: not available.
- Delisted list mostly 2020 onward (cannot fix pre-2020 survivorship alone); symbol changes for India only from 2026-02.
- Bulk endpoints are rate-limited separately: `eod-bulk` answered the second call with 429.

**Pipeline status (FACT: `docs/fmp/14`, `evidence/E-promotion-2026-12-22.md`, `governance/providers/fmp-datasets.toml`):** 16 datasets promoted 2026-12-22 (approved by Hari Mosoju; entries written by Claude at the operator's instruction), all `backtest_eligible = false`: `profile_bulk`, `delisted_companies`, `symbol_changes`, `sp500_constituent`, `sp500_constituent_history`, `dividends`, `earnings`, `splits`, `balance_sheet_statement`, `cash_flow_statement`, `income_statement` (PROMOTED) and `dividends_in`, `splits_in`, `balance_sheet_statement_in`, `cash_flow_statement_in`, `income_statement_in` (RESEARCH_ONLY). `eod_full` **FAILED all five gates** (E10-S1) and must not be approved. `eod_bulk` and `income_statement_bulk` were stopped by 429. Usage ledger: 27,556 lines through 2026-12-23.

**Gates and cross-checks already run:** NSE close cross-check (6 of 7 pass; RELIANCE adjustment), US close cross-check (4 of 5), corporate actions 4/4, holidays agree, US price gate (FAIL), NSE eod-bulk cross-check (DISAGREES, one date, FMP re-adjusts history), ledger reconciliation (FAIL 87.8%), SEC restatement check (LOOKAHEAD_MATERIAL 2.5% pooled; worst revenue 5.8%). Standing disagreement report: `fmp_disagreement_report.py` → `E14-S2-provider-disagreement.md`.

**Refresh policy** (`services/backtesting/providers/refresh.py FMP_RULES`): reference lists monthly; splits/earnings weekly via calendars then per symbol; dividends monthly per symbol; statements weekly for symbols with an earnings date; `eod_bulk` daily per session; `income_statement_bulk` quarterly (first run as a trial; FMP's fiscal-year labels for April–March companies unverified); per-symbol prices on demand.

### 5.3 Normalisation and storage per provider (FACT)

| Provider | Raw landing | Normalisation | Curated location | Consumer |
|---|---|---|---|---|
| NSE Bhavcopy | `raw/bhavcopy/ingest_date=` | `_parse_bhavcopy` EQ rows → canonical Parquet | `lake/ohlcv/market=NSE`, `lake_v2/nse-cal-v1` | qe books, qe.ai, studies |
| Yahoo/Nasdaq | `quarantine/us_eod/source=` | `parse_yahoo`, `parse_nasdaq`, returns-space validation | `lake/ohlcv/market=US` | US RPLITE book, LEAN export |
| Zerodha | `raw/zerodha_*` manifests | `_candles_to_frame`, IST | `lake/ohlcv/.../interval=1m|5m|15m`, `segment=INDICES` | intraday studies (retired), qe.ai regime (VIX) |
| F&O Bhavcopy | `raw/fo_bhavcopy`, `raw/fo_futures` | legacy + UDiFF parsers | `lake/options`, `lake/futures` | options/futures studies (closed) |
| NSE announcements | `raw/nse_announcements/ingest=` | sanitise, screen, validate | `ai_corpus/curated/announcements.jsonl` | qe.ai news tool, `announcement_dates.py` |
| FMP | `quarantine/fmp/dataset=/ingest_date=` | curators per dataset; resolver-bound | `lake/reference/*`, `lake/fundamentals/*`, (`lake_v2/us-fmp-v1/builds/` designed) | research loaders; `qe/data/{fundamentals,universe}.py` (unwired) |

---

## Section 6 — Existing Backend and Storage Architecture

### 6.1 Research plane (FACT)

The research plane has no services. State is files, listed in §2.3. Compute is pandas and pyarrow on one laptop; the largest frame is a daily panel for one market (a few hundred MB) (`docs/fmp/12` §3). Whole-market scans over about 49,000 small files are slow in pandas; DuckDB was approved as an optional read-only library (ADR-047) but is not used by any code.

Performance mechanisms that exist: predicate pushdown via pyarrow dataset over the file list a query touches (`qe/data/panel.py load_panel` reads five columns); the FMP price curator writes streaming (`Curator.streaming`) so promote does not hold a whole table; the fundamentals loader reads one (market, statement, freq, symbol) file at a time with a small LRU cache; eviction pre-flight before any read.

Backups: `fmp_backup.py` (write-once, versioned manifests) for raw FMP responses, ledger and registry; everything else relies on iCloud sync and git. `docs/fmp/12` §7 recommends one offline copy monthly.

### 6.2 v1 trading plane (FACT, frozen)

Design in `architecture/system_design.md` and `docs/06_aws_infrastructure.md`: EC2 ARM64 ASGs per service, MSK Serverless with IAM auth on port 9098, 13 DynamoDB tables (GSIs on `orders`: `signal-index`, `status-index`, `account-index`, `symbol-status-index`; TTLs on hot tables; autoscaling policies), five S3 buckets with lifecycle rules (TASK-003), CloudWatch alarms and dashboards, Secrets Manager, VPC endpoints for S3 and DynamoDB. Local development runs the same services on docker-compose with LocalStack and Redpanda; all 19 paper sessions ran locally.

### 6.3 Data access abstractions (FACT)

| Abstraction | Code | Used by |
|---|---|---|
| `OhlcvLake.resolve_files / load_bars` | `qe/data/lake.py` | qe engine |
| `resolve_panel_files / load_panel` | `qe/data/panel.py` | qe engine, qe.ai |
| `LiveLakeFeed` | `qe/data/feed.py` | qe paper |
| `open_pinned_build`, `Fundamentals`, `IndexUniverse` | `qe/data/pinned_build.py`, `fundamentals.py`, `universe.py` | nothing yet |
| `DataCatalog`, `load_candles` (local or `s3://`, CSV or Parquet) | `services/backtesting/s3_data_catalog.py`, `data_loader.py` | lab validators |
| `ProviderAdapter` protocol (`plan`, `fetch`, `validate`, `curate`, `describe`) | `services/backtesting/providers/base.py` | FMP adapter |
| `BarSource` protocol (`DataFrameBarSource`, `ParquetBarSource`) | `services/backtesting/replay_engine.py` | lab replay |
| `FeatureReader` | `services/shared/features/feature_reader.py` | v1 ai_engine, risk_engine |
| `UniverseDataSource` (`YamlDataSource`, `NseApiDataSource`, `NseCsvDataSource`) | `services/shared/universe/data_sources.py` | v1 universe builder |

### 6.4 Batch, workers, event-driven (FACT)

No batch framework. Each downloader is its own loop with its own pacing and retries (D6 in `docs/fmp/01`); the FMP pipeline is the only shared ingestion framework (ADR-048). The v1 plane is event-driven over Kafka with retry and DLQ topics. The AWS lab designed EventBridge + Step Functions + Bedrock for on-demand analysis (`docs/backtesting/aws-serverless-genai-backtesting-design.md`), not built.

### 6.5 Retention, partitioning, indexes (FACT)

- Lake: Hive partitions `market / segment / symbol / interval / year`; no compaction; raw retained forever by policy (raw FMP responses are irreplaceable: a re-pull returns today's view).
- S3 lifecycle (Terraform): tick data IA 30d → Glacier IR 90d → Deep Archive 365d; OHLCV and logs IA 90d → Glacier IR 365d; backtest results versioned, never expired; model artifacts noncurrent expiry 730d.
- DynamoDB: TTLs on `latest-prices` (24h), `candle-cache` (2h), `features` (24h/7d), `sessions` (48h), regime and recommendation logs (30d), universe snapshots (30d).

### 6.6 Deployment status (UNVERIFIED)

Terraform for `dev`, `staging`, `prod` and `backtest` validates in CI. `docs/live-readiness/infra-discovery-report.md` lists blockers before `terraform apply`; `docs/architecture/current-state.md` says `ai_engine` is not deployed in prod; the 2026-12-06 ecosystem report states the Terraform was "checked offline; never applied" for the trading stack (`docs/architecture/ecosystem-integration-report-2026-12.md` §2.2). This discovery did not query an AWS account. The architect should assume **no AWS resources are known to be running** until the operator confirms.

### 6.7 Monitoring and observability (FACT)

- qe: the journal is the only ground truth; `python -m qe report` renders it; `qe.ai` has the same model (`docs/operations/observability.md`). No alerting path exists for a missed cadence or a stale lake.
- Research data: gate reports per ingest, the usage report, the standing disagreement report, `lake_quality_scan.py`, snapshot verification.
- v1: CloudWatch namespaces and alarms (design), `monitoring_agent` with Slack notify, `paper_trading_monitor.py`, `paper_session_report.py`.

---

## Section 7 — Existing Market-Data Consumers

| Consumer | Datasets | Storage and access | Cadence and latency need | Adjusted? | PIT fundamentals? | Corporate-action awareness | Own transforms | Duplicated data | Format assumptions | Future integration point |
|---|---|---|---|---|---|---|---|---|---|---|
| **NSE factor books** `qe study` / `qe paper` (`configs/qe_delivery_book*.yaml`, `qe_momentum_book*.yaml`) | NSE EQ daily close, volume, delivery % | Legacy `lake/` via `OhlcvLake` and `load_panel`; snapshot per run | Monthly EOD rebalance; "live" = freshest EOD row; fails closed if lake older than `max_data_age_days` | Unadjusted; dislocation filter drops symbols with corporate-action-like jumps (`qe/universe.py`) | No | Filter only | Turnover, trailing delivery mean, 12-1 momentum, top-N liquid universe, fund filter by ticker tokens | No | Ticker key; IST; EQ segment; `RELIANCE` reference symbol | A versioned, calendar-correct NSE daily table with delivery data, served by snapshot id; any root switch is a human rebind (ADR-042) |
| **US RPLITE book** `qe_us_rplite_book*.yaml` | US daily close for SPY, TLT, GLD | `lake/ohlcv/market=US` via the same loaders with `tz=America/New_York` | Monthly; not yet activated | Split-adjusted close (Yahoo) | No | None needed (ETFs) | Inverse-vol weights, 63-day lookback | No | `SPY` reference symbol; USD costs | Same as above for US; needs a NYSE calendar (none exists) |
| **qe.ai research** (`configs/qe_ai_research*.yaml`) | Corrected NSE close/turnover/delivery, INDIAVIX, CA ledger v1, announcements corpus | Pinned `lake_v2/nse-cal-v1` snapshot `ds-55f743b2f32a4243`, calendar v1, ledger v1 (`qe/ai/tools/datasource.py` refuses any mismatch) | Offline; freshness guard refuses stale prices (not VIX or news) | Unadjusted; metrics omitted across ledger events | Not yet (E16-S2 decided design O4; UNAVAILABLE in force) | Ledger pinned; omission not adjustment | Close-only indicators, regime proxy, risk metrics | No | ISIN unavailable; ticker masking for contamination | Point-in-time price, fundamentals (PROMOTED only, no ESTIMATED), news with `knowledge_ts`; `qe.data.fundamentals` behind the import allowlist |
| **Study scripts** `scripts/backtest/run_*.py` | Legacy lake, options, futures, indices | Direct file reads | Batch | Mostly unadjusted | No | Varies | Each its own | Some rebuild panels | IST | Read-only analytical access; most tracks are closed (consolidation memo) |
| **Walk-forward and gates** `qe/research/walkforward.py`, `scripts/paper/check_forward_gate.py` | Lake panels; qe summaries | Files | Monthly | as books | No | as books | Gates pre-registered | No | | Must keep reading identical bytes (snapshot pinned) |
| **LEAN cross-check** `export_lake_to_lean.py` | US lake | Exports `adj_close`-scaled CSV to `backtest-data/lean-workspace/data/us_eod_tr/` | On demand | Total return | No | Via adj_close | Scales OHL by adj factor | Yes (export copy) | LEAN custom-data CSV | A platform export format for engines |
| **Instrument master and FMP curators** | Lake directory names, EQUITY_L, us_universe.json, promoted FMP builds | Build directories | Per promotion | n/a | n/a | n/a | Identity resolution | No | `&`→`_` directory names | The platform's security-master build inputs |
| **Research loaders** `fundamentals_loader.py`, `us_universe.py`, `announcement_dates.py` | Fundamentals builds, membership + instruments builds, raw announcements | Build directories (no "latest") | On demand | n/a | **Yes**: `available_at` tiers, revisions, opt-in for ESTIMATED | n/a | Version numbering across builds | No | | The platform's PIT query semantics |
| **Quality and reconciliation** `lake_quality_scan.py`, `fmp_*_gate/crosscheck/disagreement`, `reconcile_corporate_actions.py`, `sec_restatement_check.py` | All roots, FMP quarantine, SEC | Direct | On demand | | | | Reports only | | | Data-quality jobs the platform should run on a schedule |
| **v1 data_ingestion / strategy_engine / ai_engine / risk_engine** (frozen) | Live ticks, confirmed 1m candles, FeatureSet, NSE universe feeds | Kafka, DynamoDB, S3 | Real time; signal age ≤ 30 s | Live prices | No | `CorporateActionFilter` from NSE API | Candle aggregation, features | `latest-prices` and `candle-cache` duplicate the live stream | `{market}#{instrument}` keys; IST market phases | If real-time is ever needed again: the platform's streaming contract (`NormalizedTick`, v3.0 envelope) |
| **alpha_engine** (frozen, advisory) | `candle-cache` | DynamoDB poll | Real time | | | | Forecasts, cost model | | | None planned |

---

## Section 8 — Reusable Capabilities

The architect should **reuse or extend** these rather than rebuild (FACT that they exist and are tested; RECOMMENDATION that they be reused):

| Capability | Code | Why it is worth keeping |
|---|---|---|
| Content-hashed snapshot and pinned-build readers | `qe/data/snapshot.py`, `qe/data/pinned_build.py` | Proven reproducibility primitive; id recomputation and per-read hashing close tampering paths; 36 manifests already depend on the format |
| Provider contract and FMP adapter | `services/backtesting/providers/{base,catalog,paging,transport,usage,ingest,validate,registry,promote,refresh}.py`, `fmp/` | Standard-library-only, resumable by request hash, row-cap aware, budget-metered, host-pinned, key-scrubbing, human-gated promotion; 20+ test files |
| Endpoint catalog with verified evidence | `fmp/catalog.toml` | Paging styles, row caps, `end_of_list_status`, `min_interval_s`, evidence fields from the probe |
| Human approval registry pattern | `governance/providers/fmp-datasets.toml` + `registry.py` | Approval pins one gate report by path and SHA-256; code never writes it; placeholder approvers rejected |
| Point-in-time rules | `services/backtesting/pit.py` | `available_at` tiers, session-open semantics, revision floor, `values_hash`, property-tested invariant |
| Reference table schemas and row validation | `services/backtesting/reference_tables.py` | Typed, keyed, nullability-checked specs; loader refuses unknown columns or versions |
| Instrument master, US extension, resolver | `instrument_master.py`, `instrument_us.py`, `instrument_resolver.py`, `instrument_enrichment.py` | Own-evidence-first identity; never replaces a primary value; resolver versioned into curated build ids |
| Point-in-time loaders with parity tests | `fundamentals_loader.py` and `qe/data/fundamentals.py`; `us_universe.py` and `qe/data/universe.py` | Two implementations proven equal; the engine-side copies respect the AI import boundary |
| Versioned session calendar | `qe/data/session_calendar.py`, `session_ingest.py`, `build_nse_calendar_v2.py` | Fail-closed on uncertain dates; evidence-based derivation; immutable versions |
| Corporate-action detection and flagging | `qe/ai/tools/corporate_actions.py`, `corporate_actions_v2.py`, `reconcile_corporate_actions.py` | A second-source detector with FMP corroboration semantics; omission rather than adjustment |
| Lake quality battery and scan | `services/backtesting/data_quality.py`, `scripts/backtest/lake_quality_scan.py` | Already found F1–F12; reusable as the platform's standing data-quality job |
| Cross-source validation in returns space | `download_us_eod.py` validate stage, `fmp_price_gate.py`, `fmp_nse_crosscheck.py` | Pre-registered gate rules and rounding-aware comparison |
| Standing disagreement report | `fmp_disagreement_report.py` | Reads source JSON reports, writes one page; the "record, never auto-resolve" policy as code |
| Eviction pre-flight | `services/backtesting/eviction.py` | Removes the most common stall; useful until the lake leaves iCloud |
| Offline write-once backup | `scripts/backtest/fmp_backup.py` | Raw responses are irreplaceable |
| Trust tiers and quarantine routing | `services/backtesting/s3_data_catalog.py` | Unknown source → LOW → quarantine, by default |
| Local-or-S3 loader | `services/backtesting/data_loader.py` | Reads the same layout from a path or an `s3://` prefix |
| Canonical event and tick models | `services/shared/events/schemas.py`, `services/data_ingestion/connectors/base.py` | If streaming returns, these are the normalised contracts |
| Zerodha rate limiter | `services/shared/zerodha/rate_limiter.py` | Token-bucket per endpoint class with priority; the historical budget is modelled |
| Cost models | `qe/costs.py`, `backtester.py IndianCostModel` | Full NSE statutory stack and US stack, parity-tested |
| Experiment registry and pre-registered gates | `qe/research/registry.py`, `gates.py` | Multiple-testing ledger; gates never relaxed |
| Design canon | `architecture/data-platform-north-star.md`, `docs/backtesting/aws-data-lake-contract.md`, `docs/fmp/07`–`11` | The reasoning behind every choice above |

---

## Section 9 — Integration Constraints

These must hold in any platform design (PRIOR DECISION unless marked RECOMMENDATION):

1. **Existing Indian equities data is an asset, not a rebuild target.** Both NSE roots, raw Bhavcopy files with SHA-256 manifests, the corrected lake's quarantine ledger, and all snapshot manifests must survive byte for byte. New data goes into new roots or new `build=` directories; nothing existing is edited (ADR-044, ADR-051; acceptance criterion "no existing Parquet file changes hash", `docs/fmp/08` §9).
2. **Strategy and backtesting workflows must keep working.** `qe study` and `qe paper` read `backtest-data/lake` by `lake_root` in frozen configs; switching a book to another root changes its config hash and requires the operator's rebind ceremony and a fresh paper period (ADR-042). The platform may add a root; it may not move a book.
3. **Snapshot ids are the reproducibility contract.** A platform that serves data to qe must be able to answer "give me exactly the bytes of `ds-…`", or expose an equivalent immutable version that qe can pin and re-verify. The journal pins `data_snapshot_id`; `check_forward_gate.py` and `qe.live_gate` read those journals.
4. **Provider precedence stays per dataset** and disagreements are reported, never auto-resolved (ADR-045). NSE Bhavcopy remains the Indian price source; Zerodha the Indian intraday and streaming source; FMP never replaces them.
5. **Trust is per dataset and approved by a person.** A platform cannot auto-promote a dataset into a backtest-eligible state. The approval must name the gate report and its hash (ADR-046). `backtest_eligible = true` requires PROMOTED.
6. **Point-in-time by construction** (ADR-050): `available_at` never copied from period end; quality tier on every fundamentals row; ESTIMATED and NONE refused by default with a journaled opt-in; revisions are rows; raw never deleted; Indian fundamentals RESEARCH_ONLY until joined to NSE announcement dates; US statements not backtest-eligible until the restatement finding is resolved (ADR-055 addendum 2).
7. **Identity is ISIN plus venue with validity dates; the lake is not rewritten** (ADR-049). Loaders join; a provider never replaces an NSE-master value.
8. **No network code in the engine.** `qe` and `qe.ai` contain no network code; the AI import allowlist (`tests/qe/ai/test_ai_boundary.py`) bans `backtesting`, `os.environ`, network modules and `subprocess`. A platform client used by qe must respect that boundary (file-based or an allowlisted `qe.data` module).
9. **Governance invariants:** backtesting recommends, a human promotes; GenAI explains, GenAI cannot trade; live trading is BLOCKED by construction; capital protection > trade count > profit (`CLAUDE.md`). Nothing in the data platform may become a path that changes paper or live behaviour.
10. **Licensing:** FMP data is personal research only until the operator records the terms; it is never committed to git or displayed to others (ADR-053). Zerodha historical data is personal-use; NSE Bhavcopy is public; Yahoo and Nasdaq endpoints are unofficial (LOW trust). AEI's Alpha Vantage data carries its own personal-use terms (ecosystem report §7.5).
11. **Existing FMP research must not be repeated.** The probe, follow-ups, gates and cross-checks in `docs/fmp/05`, `evidence/` are the evidence base; a new platform should ingest from the same catalog and reuse the same gate rules.
12. **Provider-specific field names stay inside adapters** (`docs/fmp/08` §1 provider neutrality; curators are the only place FMP names appear).
13. **No new service without a consumer** (ADR-047 reasoning) — RECOMMENDATION that the architect treat this as a constraint to justify, not a prohibition: the platform will serve two consumers, which is the "second writer / second machine" trigger ADR-047 named for revisiting PostgreSQL, a scheduler, and object storage.
14. **Application-specific logic stays application-owned:** strategy semantics, cost models, risk, journals, the AI layer, the NSE universe modes and promotion gates, the v1 trading stack.

---

## Section 10 — Centralized Platform Requirements Derived From QuantEmbrace

**Mandatory (M)** means QuantEmbrace cannot adopt the platform without it. **Enhancement (E)** means valuable but not blocking.

### 10.1 Data acquisition and backfills

- **M1** Ingest NSE daily Bhavcopy from the official archive with source-date validation and a versioned session calendar; keep raw files verbatim with SHA-256; refuse a file whose own date differs from the requested date (the holiday-file trap).
- **M2** Ingest FMP through the existing catalog semantics: paging styles, row caps treated as incomplete, `end_of_list_status`, per-dataset pacing (`min_interval_s`), stop on 429, budget caps, a usage ledger (FMP has no usage headers), host pinning, header auth, key scrubbing.
- **M3** Backfill is per approved plan per dataset wave, never implicit; each wave ends with a gate report.
- **E1** Zerodha intraday and index history via the 3 req/s historical budget (needed only if an intraday consumer returns; today none exists).
- **E2** NSE F&O Bhavcopy chains (the options track is closed; keep the data readable).

### 10.2 Incremental updates and operations

- **M4** Idempotent incremental refresh by deterministic request or file key; resumable after interruption; a rerun is a no-op.
- **M5** Incremental writes must **merge, not overwrite**, a partition, and must never rewrite bytes an existing snapshot pins (the F10 class). RECOMMENDATION: new builds or immutable versions per refresh, as the FMP pipeline already does.
- **M6** Refresh cadences per dataset as in `FMP_RULES` (daily `eod_bulk`, weekly calendars and statements for symbols with earnings, monthly reference and dividends, quarterly bulk statements with `first_seen_at`).
- **M7** Freshness tracking per dataset that is observable to consumers (the qe freshness guard covers prices only; VIX and news staleness are manual checks today).
- **E3** Scheduler-driven execution with exception-only operator intervention; alerting on a missed cadence.

### 10.3 Raw preservation, normalisation, storage

- **M8** Raw zone immutable; corrections are new pulls; raw FMP responses retained forever (irreplaceable).
- **M9** Canonical tables use QuantEmbrace's column names (provider names only in adapters), carry `provider`, `provider_dataset`, `raw_ref`, `retrieved_at`, `schema_version`; additive schema changes only; a loader that refuses unknown columns and versions.
- **M10** Storage in open columnar files with Hive partitions, readable by pyarrow without a service, in the S3 key layout of `aws-data-lake-contract.md` §4 (local or object storage).
- **E4** Fewer, larger files for whole-market scans (one file per symbol or per year-market), compaction, or a table format (Iceberg is the north-star target, deferred by ADR-037 and `docs/fmp/07` §6).

### 10.4 Dataset versioning and reproducibility

- **M11** Immutable, content-addressed dataset versions that a consumer can pin and re-verify; a manifest format at least as strong as `ds-` snapshots (path, size, SHA-256; id recomputed on load).
- **M12** Build lineage: which raw ingest, which curator version, which instrument-master build and resolver rules, which calendar version produced a table.
- **M13** Backtesting reproducibility: a run that names a version must read identical bytes years later; the run journal records the version id.

### 10.5 Data quality and reconciliation

- **M14** Gate report per ingest (integrity, completeness by replaying paging rules, schema, content checks) with a deterministic SHA-256; PASS promotes nothing.
- **M15** Cross-provider reconciliation in returns space with pre-registered rules; a standing disagreement report; disagreements never change the primary.
- **M16** The quality battery of `data_quality.py` plus the lake-scan checks (holiday rows, stale dates, PREV_CLOSE continuity, session coverage against the calendar, ISIN coverage, snapshot verification), run on a schedule, per market timezone.

### 10.6 Canonical models and identity

- **M17** A security master with QuantEmbrace's `instrument_id` semantics (ISIN + venue, validity dates, precision flag, provider symbol map) or a documented bijection to it; NSE equity master primary for Indian rows; nothing guessed; unresolved symbols counted, never stored under a guessed id.
- **M18** Corporate actions with `action_seq` keys and `corroboration`; earnings events; index membership with explicit unknown-start handling.
- **M19** Market calendars as versioned, digest-checked artifacts with CONFIRMED / UNVERIFIED / UNKNOWN statuses; a NYSE calendar (missing today); a changed classification is a new version.
- **E5** Dividends, demergers and rights for NSE from an exchange feed (FMP does not expose demergers or rights; the detector ledgers have none).

### 10.7 Point-in-time correctness

- **M20** `available_at` + `available_at_quality` on every revisable fact, derived by written rules, never equal to or before `period_end`; revisions stored as rows with `first_seen_at` and `values_hash`; as-of queries at session open; opt-in for ESTIMATED recorded in the consumer's journal.
- **M21** Knowledge time on documents (`knowledge_ts`, `fetched_at`, version time) kept separate; no forward fill; a document fetched after a cutoff flagged.
- **M22** Restatement awareness for US statements: either SEC-derived first-filed values, re-dated restated periods, or item-level eligibility (ADR-055 addendum 2 lists the options).

### 10.8 Access

- **M23** File-level access to curated tables and snapshots for `qe` (pyarrow, no network, no service dependency at run time).
- **E6** SQL and analytical access (DuckDB over the same files is the approved first step; a query service is not required by QuantEmbrace).
- **E7** A market-data API for AEI-style consumers (QuantEmbrace has no API consumer).
- **E8** Cache integration: QuantEmbrace has no cache need in the research plane; v1's DynamoDB hot cache is frozen.

### 10.9 Streaming

- **E9** None required today. If an intraday consumer returns, the v1 `NormalizedTick` and v3.0 envelope are the contracts, Zerodha WebSocket the source, and a one-way tee from live ticks to the raw zone the north-star design (`data-platform-north-star.md` §4.3). FMP's WebSocket is unverified and its Indian data is 15-minute delayed.

### 10.10 Monitoring, security, licensing

- **M24** Secrets never in files, logs, reports or prompts; key read only at fetch time; scrubbed from echoed bodies.
- **M25** Usage metering per provider against published allowances; pre-flight refusal above a ceiling.
- **M26** Licence scope recorded per provider and enforced (personal research for FMP until terms are read; no redistribution).
- **E10** Alerting on cadence misses, gate FAILs, snapshot verification failures.

---

## Section 11 — Cross-Platform Architecture Considerations

RECOMMENDATIONS and questions for the architect; nothing here is decided.

### 11.1 Capabilities that could become shared platform services

| QuantEmbrace capability | Shared-service candidate | Notes |
|---|---|---|
| FMP provider pipeline (catalog, paging, budget, ledger, gate, registry, promote) | Provider acquisition service | Already provider-neutral in its core; the FMP adapter is one implementation. AEI's Alpha Vantage adapter was built from documentation and never run live (ecosystem report §2.1) |
| Instrument master + resolver | Security master service | QuantEmbrace covers NSE, BSE cross-listings and US; AEI is US ticker-keyed |
| Point-in-time rules and loaders | PIT query semantics | AEI's PIT is design-only (its ADR-035 d5); QuantEmbrace's is built and tested |
| Snapshot manifests and pinned builds | Dataset versioning | Must be preserved as a compatible format or wrapped |
| Session calendars | Calendar service | NSE versions exist; NYSE missing; AEI has none |
| Quality battery, gates, disagreement report | Data-quality jobs | Both platforms need them |
| Usage ledger and budget | Provider quota service | FMP returns no headers; a shared key needs one meter |

### 11.2 Models that can seed a canonical cross-platform contract

- Canonical OHLCV columns and the `timestamp = bar close in exchange tz, stored UTC` rule.
- `instrument_id`, `provider_symbols`, `sources`, validity precision.
- Fundamentals row with `available_at`, `available_at_quality`, `revision`, `values_hash`, `extra`.
- Corporate actions schema 2, earnings events, index membership.
- Provenance columns and `_build.json`.
- Calendar `SessionInfo`.
- The RSX v1 record envelope proposed in the ecosystem report (`rsx_version`, `entity`, `field`, `value` as decimal string, `knowledge_ts_utc`, `knowledge_basis`, `version`, `supersedes`, `finality`, `formula_version`) is a prior design for an AEI → QE file exchange; it overlaps the fundamentals contract and should be merged, not duplicated.

### 11.3 Schemas that should stay application-owned

QuantEmbrace: `RunConfig`, journals, `Panel`, strategy semantics, cost models, gates, experiment registry, the AI corpus `Document` and `ResearchSignal`, the v1 trading contracts, NSE universe modes and promotion gates, options and futures chain layouts. AEI (per the ecosystem report): `holding`, alerts, screener metrics, `calc_run` formulas, its SQLite schema.

### 11.4 Integration boundaries to establish

1. **Platform → QuantEmbrace:** immutable versioned tables on a filesystem or object store, readable by pyarrow, with manifests qe can pin; no runtime network dependency in `qe`; a `qe.data` module on the AI allowlist if `qe.ai` reads them.
2. **Platform → AEI:** whatever AEI's handoff specifies (SQL or API); do not let that choice force a service into QuantEmbrace's read path.
3. **Approvals:** one human-edited registry per provider, read by both consumers; `backtest_eligible` semantics preserved for QuantEmbrace.
4. **Disagreement handling:** the primary per dataset is a platform decision recorded once, with QuantEmbrace's current precedence table as the default.

### 11.5 Technology choices to evaluate against AEI

| Topic | QuantEmbrace position | AEI position (from the ecosystem report) | To reconcile |
|---|---|---|---|
| Relational store | None (ADR-005, ADR-047) | SQLite WAL schema v18, supersede-not-edit history | Whether metadata and provenance live in a database, and which |
| Orchestration | None; operator-run | Airflow 3.3.2 local (dev-only) | Platform scheduler; the brief names Airflow |
| Object storage | Local filesystem in S3 layout; S3 designed | Not stated | Local vs S3 vs MinIO; iCloud must be left |
| Query engine | pandas, pyarrow; DuckDB optional | SQL over SQLite | DuckDB over Parquet is a cheap bridge |
| Table format | Parquet + manifests; Iceberg deferred | n/a | When, if ever, Iceberg |
| Identity | ISIN@venue | ticker | Security master |
| Knowledge time | `available_at` tiers (lake), `knowledge_ts` (documents) | design-only | One vocabulary |
| Provider for US data | FMP (prices failed gate; reference and fundamentals promoted) and free Yahoo/Nasdaq | Alpha Vantage (never run live) | Two paid US providers for one owner; reconcile precedence and licence scope |
| Runtime host | Operator's Mac, iCloud | Docker, loopback-only | An always-on host is an open operator decision (ecosystem report §10.1) |

### 11.6 Where designs conflict today

- The north star (`data-platform-north-star.md`) prescribes Iceberg-on-Glue, WORM raw and Athena; ADR-037 and `docs/fmp/07` deliberately deferred all of it. The architect must decide whether the two-consumer platform is the trigger.
- `aws-data-lake-contract.md` specifies a stored `adj_factor`; the lake computes adjustment at read time and the FMP design keeps that. The north star also prescribes bitemporal `available_at` on every fact, which the fundamentals table has and the price tables do not.
- The ecosystem report proposes file-based RSX snapshots from AEI into QuantEmbrace's quarantine; a centralized platform replaces that direction of flow. The `knowledge_ts` rules in that proposal (reported date at close, `period_end + 75/90 days` lagged estimates) differ from `pit.py` (next session open after filing date; 60/90-day ESTIMATED lags). One rule set must win.
- Path conflicts the lab documented (`backtest/results/{run_id}/` vs `backtests/{strategy}/{timestamp}/`) were resolved in favour of the contract; `commands/run_backtest.yaml` may still carry stale references (`aws-phase0-discovery-report.md` §16).

---

## Section 12 — Known Gaps and Unresolved Decisions

Full list with owners and suggested resolution paths in `CENTRALIZED_PLATFORM_DISCOVERY_GAPS.md`. Summary by kind:

**Missing implementation**
- No scheduler, no alerting, no API, no SQL access, no NYSE calendar, no stored features, no dividends/demergers/rights for NSE, no `lake_v2/us-fmp-v1` (gate FAIL), no RSX ingest, no streaming tee to raw, no restore command for the backup.
- `qe.data.fundamentals` and `qe.data.universe` are built but wired into nothing; the `qe.ai` fundamentals tool is a decided design (O4) not implemented.
- INDIAVIX and NIFTY50 series end 2025-12-31; `us_universe.json` is stale by design.

**Missing documentation**
- Options and futures chain schemas are only in scripts.
- Intraday symbol coverage (46 per doc 02 vs 229 `interval=1m` directories observed) is unreconciled.
- Whether any AWS environment has ever been applied.

**Unverified external provider capability**
- FMP WebSocket, FMP licence terms, FMP bandwidth accounting (wire vs decoded), FMP's real rate limit, FMP's fiscal-year labels for April–March companies, BSE-only price depth in general, India 5-minute start date, FMP history revision frequency (first re-pull due about 2027-01-20).
- Alpaca and IBKR eligibility for a resident Indian (ecosystem report D3).

**Architectural decisions not yet made**
- Move `backtest-data/` off iCloud; always-on host.
- Switch the NSE books to the corrected root (changes config hashes).
- Adopt calendar v2 and ledger v2 in consumers; governance for FMP-located sessions.
- Resolve the US statements restatement finding (three listed options).
- Whether `qe.ai` may read RESEARCH_ONLY Indian fundamentals.
- Iceberg or a database for the two-consumer platform.
- One knowledge-time vocabulary across `available_at`, `knowledge_ts`, RSX.
- Provider precedence between FMP and Alpha Vantage for US data.

**Technical debt**
- Legacy root holiday rows and the 2019 gap; EQ-only series; ISIN null; in-place rewrite of current-year partitions; about 49,000 small files; iCloud duplicates; silent download failures; two interpreters; `exchange_calendars` not in requirements though used by scans.

**Future requirements**
- Second consumer (AEI) with API or SQL access; shared FMP key metering; streaming if intraday research reopens; multi-market calendars; F&O instrument keys.

---

## Section 13 — Architecture Decision Evidence

| # | Finding | Evidence (path) | Status | Rationale (where recorded) | Platform implication | Confidence |
|---|---|---|---|---|---|---|
| 1 | Two planes share one repo: frozen v1 Kafka stack and primary `qe` engine | `docs/architecture/current-state.md`; `CLAUDE.md`; ADR-037/038 | Implemented | ADR-037 context (bug classes, proxy divergence) | Platform serves `qe` first; v1 contracts matter only if streaming returns | High |
| 2 | Lake is local Parquet in S3 key layout under iCloud | `backtest-data/` tree; `docs/fmp/01` §4; memory `icloud_lake_eviction` | Implemented | `daily-bhavcopy-ingestion-design.md` no-overbuild principle | Lift to object storage is a copy; eviction must be designed out | High |
| 3 | No relational DB, cache service, scheduler, DuckDB or Iceberg in code | `services/requirements.txt`; grep; ADR-005; ADR-047 | Fact | ADR-005 (KV access patterns), ADR-047 (one operator, few jobs) | Two consumers are ADR-047's own revisit trigger | High |
| 4 | Snapshot = content hash of exact files; id recomputed on load | `qe/data/snapshot.py`; ADR-055 addendum 2 | Implemented | reproducibility principle | Versioning format to preserve or wrap | High |
| 5 | Two NSE roots; books read the legacy one with known holiday rows | `configs/qe_*_book.yaml`; E03-S1 F2/F4; D3 | Implemented defect | ADR-042 (hash drift risk) | Root switch is a governance event | High |
| 6 | Calendar v1 adopted; v2 built, unused; no NYSE calendar | `governance/calendars/`; `nse-calendar-implementation-2026.md`; `E03-S2-calendar-v2.md` | Partial | fail-closed design | Calendar service needed | High |
| 7 | CA ledger v1 adopted, incomplete; v2 built; FMP actions promoted; no dividends in ledgers | `governance/corporate_actions/`; `E12-S3-*`; registry | Partial | omission-not-adjustment policy | Corporate-action service with corroboration | High |
| 8 | FMP pipeline built, 16 datasets promoted, none backtest-eligible; `eod_full` FAIL | `docs/fmp/14`; `E-promotion-2026-12-22.md`; `E10-S1`; `fmp-datasets.toml` | Implemented | ADR-044…055 | Reuse adapter; do not re-probe | High |
| 9 | Indian fundamentals lack publication dates; US statements carry restatements under original dates | `docs/fmp/05` §5; `E11-S1-sec-restatement-results.md` | Fact | ADR-050; ADR-055 addendum 2 | PIT service must handle both | High |
| 10 | Identity: ISIN@venue master built from own evidence then enriched; ISIN coverage NSE 66.4%, US 100% | `instrument_master.py`; `E12-S1-enriched-build.md`; ADR-049 | Implemented | lake not rewritten | Seed for a shared security master | High |
| 11 | Provider precedence per dataset; FMP cross-check only for NSE prices | `docs/fmp/07` §5; ADR-045; E10-S2 (FMP re-adjusts history) | Decided and evidenced | RELIANCE 0.923 factor | Default precedence table | High |
| 12 | FMP bulk endpoints 429 after one call; `min_interval_s` 300 s | runbook §6; ADR-055 addendum 2; catalog | Implemented | operator pacing decision | Quota service | High |
| 13 | Engine never imports network code or `backtesting`; AI allowlist enforced by AST test | `tests/qe/ai/test_ai_boundary.py`; `ai-quant-boundary.md` | Implemented | ADR-043 | Platform client design for qe | High |
| 14 | Monthly cadence stalled since 2026-07-15; lake refreshed to 2026-09-30 on 2026-10-01 | `remaining-tasks.md` QE-OPS-001; `raw/bhavcopy/ingest_date=2026-10-01`; journals | Fact | — | Scheduling and alerting are value even without strategy edge | High |
| 15 | US promote overwrote partitions (fixed 2026-12-22, merge) | `E03-S1-us-restore.md`; `download_us_eod.py` | Fixed | — | Immutable versions per refresh | High |
| 16 | NSE refresh rewrites current-year partitions in place; older snapshots stop verifying | `data-refresh-preflight.md` §2; E03-S1 F10 | Open defect | — | Same | High |
| 17 | AWS Terraform exists for 4 environments; deployment never confirmed | `infra/terraform/`; ecosystem report §2.2; `current-state.md` | Unverified | — | Assume nothing is running | Medium |
| 18 | v1 streaming contracts exist (`NormalizedTick`, v3.0 envelope, candle-cache, features) | `services/shared/events/schemas.py`; `connectors/base.py` | Implemented, frozen | ADR-010/011/013 | Only relevant if intraday returns | High |
| 19 | AEI integration researched as file-based RSX; not built | `ecosystem-integration-report-2026-12.md` | Proposal | §4.3 reasons for files | Superseded by a central platform; reuse the `knowledge_ts` thinking | High |
| 20 | North star prescribes Iceberg/Glue/Athena; deferred | `data-platform-north-star.md`; ADR-037 item 5; `docs/fmp/07` §6 | Vision | lock-in and repro arguments | Decide at platform scope | High |
| 21 | Intraday symbol count differs between doc and disk | `docs/fmp/02` (46) vs `ls` (229 dirs) | Unreconciled | — | Inventory check before migration | Low |
| 22 | Options/futures chains exist with script-defined schemas | `lake/options`, `lake/futures`; downloaders | Implemented, track closed | consolidation memo | Keep readable; no platform priority | Medium |

---

## Section 14 — Research Preservation Inventory

The complete index with descriptions is `QUANTEMBRACE_RESEARCH_PRESERVATION_INDEX.md`. The must-read set, in order:

1. `docs/fmp/01-existing-architecture.md` … `14-implementation-roadmap.md` — the FMP programme from discovery to roadmap, with ADR text in `13`.
2. `docs/fmp/05-fmp-api-verification-results.md` and `docs/fmp/evidence/` — every probe, gate, cross-check and reconciliation result.
3. `architecture/data-platform-north-star.md` — the 20-year vision and its reconciliation with existing docs.
4. `docs/backtesting/aws-data-lake-contract.md`, `no-lookahead-rules.md`, `daily-bhavcopy-ingestion-design.md`, `intraday-data-procurement-memo.md` — the lake canon and the data-procurement reasoning.
5. `docs/architecture/nse-trading-calendar-validation.md`, `nse-calendar-implementation-2026.md`, `corporate-action-flagging-2026.md`, `data-refresh-preflight.md`, `price-refresh-2026-09-30.md` — calendar, corporate-action and refresh engineering.
6. `docs/architecture/ecosystem-integration-report-2026-12.md` — the prior AEI integration research (RSX, knowledge-time rules, broker and regulatory findings).
7. `memory/decisions.md` ADR-005, 006, 037, 041, 042, 043, 044–055 — the decisions and their alternatives.
8. `docs/runbooks/fmp-ingestion-runbook.md`, `qe-operator-runbook.md` — how the pipelines are operated today.
9. `docs/strategy/research-program-consolidation-2026-06-20.md` and `governance/research-eliminated-families.yaml` — what research is settled, so the platform is not built for consumers that will not exist.

---

### Validation of this handoff

- Architecture inspected: `qe/`, `services/backtesting/`, `services/shared/`, `services/data_ingestion/`, `scripts/backtest/`, `configs/`, `governance/`, `infra/terraform/`, `.claude/`, `agents/`, `hooks/`, CI workflows, `backtest-data/` directory tree and build metadata (directory listings and `_build.json`; Parquet contents were not re-read, the E03-S1 scan of 2026-12-22 is cited for row-level facts).
- Not verified: AWS account state; FMP account dashboard figures; Parquet row counts beyond the scan; the 229-directory intraday count against doc 02.
- No application code, config, governance file or lake file was modified. The five documents under `docs/architecture/` are the only writes.
