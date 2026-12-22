# 01 — Existing Architecture (As-Is)

Status: discovery finding, 2026-12-21. Describes what is in the repository today. Nothing here is a proposal.

## 1. Two systems behind one wall

QuantEmbrace is two systems that share a repository and almost nothing else.

| System | Purpose | State | Where |
|---|---|---|---|
| v1 intraday trading stack | Real-time NSE/US signal-to-order pipeline | Frozen fallback; its strategies are retired (ADR-033/034) | `services/`, `infra/terraform/`, `docker-compose.yml` |
| `qe` research and positional-paper engine | Deterministic backtest and paper engine over a local Parquet lake | Active; this is where research happens | `qe/`, `scripts/backtest/`, `backtest-data/` |

FMP integration concerns the second system only. The v1 stack is listed for completeness and is not touched.

```mermaid
flowchart TB
  subgraph EXT[External sources]
    NSE[NSE archives<br/>Bhavcopy, F&O, announcements, EQUITY_L]
    KITE[Zerodha Kite<br/>historical + WebSocket]
    YH[Yahoo + Nasdaq<br/>US daily, free]
    ALP[Alpaca WebSocket]
  end

  subgraph RES[Research plane — local files, no services]
    DL[scripts/backtest/download_*.py<br/>operator-run downloaders]
    RAW[backtest-data/raw + quarantine<br/>verbatim files + manifests]
    LAKE[backtest-data/lake and lake_v2<br/>Hive-partitioned Parquet]
    SNAP[_snapshots/ds-*.json<br/>SHA-256 pinned file lists]
    GOV[governance/<br/>calendar v1, CA ledger v1, experiment registry]
    QE[qe engine<br/>study / paper / report]
    AI[qe.ai advisory layer<br/>offline, never imported by qe]
    J[journals/*.jsonl<br/>paper_book/*.json]
  end

  subgraph V1[v1 stack — frozen fallback]
    DI[data_ingestion] --> K[(Kafka)]
    K --> SE[strategy_engine] --> AE[ai_engine] --> RE[risk_engine] --> EE[execution_engine]
    DI --> DDB[(DynamoDB<br/>latest-prices, candle-cache, orders, ...)]
    DI --> S3[(S3 ticks)]
  end

  NSE --> DL
  KITE --> DL
  YH --> DL
  DL --> RAW --> LAKE --> SNAP
  LAKE --> QE --> J
  GOV --> QE
  LAKE --> AI
  GOV --> AI
  KITE --> DI
  ALP --> DI
```

## 2. Research plane components

| Component | What it does | Evidence |
|---|---|---|
| Downloaders | One script per source. Operator-run from the laptop, idempotent by file presence, write verbatim raw files plus a manifest, then normalise to Parquet | `scripts/backtest/download_bhavcopy.py`, `download_us_eod.py`, `download_fo_bhavcopy.py`, `download_fo_futures.py`, `fetch_zerodha_intraday.py`, `fetch_zerodha_indices.py`, `download_nse_announcements.py`, `fetch_earnings_calendar.py` |
| Lake reader | Read-only loader over `ohlcv/market=/segment=/symbol=/interval=/year=/part-*.parquet`. Fails closed if a symbol has no files | `qe/data/lake.py` (`OhlcvLake`) |
| Panel loader | Wide date-by-symbol matrices of close, turnover and delivery | `qe/data/panel.py` |
| Snapshots | Content-hashed manifest of exactly the files a run reads. Any later change to the lake is detectable | `qe/data/snapshot.py`, `backtest-data/lake/_snapshots/` (16 manifests) |
| Session calendar | Versioned, immutable NSE calendar derived from raw evidence. Fails closed on unverified dates | `qe/data/session_calendar.py`, `governance/calendars/nse-session-v1.json` |
| Corrected lake build | Rebuilds the NSE daily lake into a new root, rejecting raw files whose own date does not match the requested date | `qe/data/session_ingest.py`, `scripts/backtest/build_corrected_lake.py` |
| Corporate-action ledger | Detects splits, bonuses and consolidations from price and volume. Versioned and immutable | `qe/ai/tools/corporate_actions.py`, `governance/corporate_actions/nse-ca-v1.json` |
| Engine | Backtest, paper and (blocked) live clocks over one event journal with a content-hashed config | `qe/engine/`, `qe/cli.py`, `configs/qe_*.yaml` |
| Advisory AI layer | Offline research agents. The fundamentals and sentiment tools always return UNAVAILABLE because no source exists | `qe/ai/`, `qe/ai/tools/unavailable.py` |
| AWS backtesting lab | Ingestor, normaliser, catalogue with trust tiers, and a data-quality battery, written for S3 | `services/backtesting/ingestion.py`, `s3_data_catalog.py`, `data_quality.py`. The AWS infrastructure for it is `[PLANNED — not yet implemented]` |

## 3. Data lineage today

```mermaid
flowchart LR
  A[NSE sec_bhavdata_full CSV] -->|verbatim + sha256| B[raw/bhavcopy/ingest_date=]
  B -->|parse EQ series, IST timestamps| C[lake/ohlcv/market=NSE]
  B -->|source-date check + calendar v1| D[lake_v2/nse-cal-v1/ohlcv]
  D --> E[snapshot ds-55f743b2f32a4243]
  D -->|price/volume detector| F[CA ledger nse-ca-v1]
  G[Yahoo + Nasdaq JSON] --> H[quarantine/us_eod/source=]
  H -->|cross-source validation gate| I[lake/ohlcv/market=US]
  I --> K[snapshot ds-b9b110ac58d57cae]
  C --> L[qe factor books]
  E --> M[qe.ai research]
  K --> N[qe US RPLITE book]
```

## 4. Storage and state

| Concern | Where it lives | Notes |
|---|---|---|
| Analytical data | Local Parquet under `backtest-data/` | Gitignored. Stored in an iCloud-synced folder; files are evicted to the cloud and must be downloaded per file before use |
| Job state and checkpoints | File presence plus `_manifest.json` per ingest | No job database |
| Research governance | JSON and JSONL files under `governance/` | Calendar, ledger, experiment registry |
| Paper-book state | JSON files in `backtest-data/paper_book/` and JSONL journals in `journals/` | |
| v1 operational state | DynamoDB (orders, positions, sessions, risk-state, candle-cache, latest-prices and others) | Terraform-defined; LocalStack locally |
| v1 messaging | Kafka (MSK Serverless in AWS, Redpanda locally) | |
| Relational database | **None.** No PostgreSQL in code, compose file or Terraform | ADR in `memory/decisions.md` rejected RDS/PostgreSQL in favour of DynamoDB |
| Analytical engine | pandas and pyarrow only | No DuckDB, no Polars |
| Scheduling | None for research. Downloaders are run by hand; the "start paper trading" cadence is an operator runbook | `docs/runbooks/qe-operator-runbook.md` |
| Monitoring | For research: the journal reader (`qe report`). For v1: CloudWatch alarms and a monitoring agent | |
| Project tracking | Markdown files (`memory/open_tasks.md`, ADRs). No Plane CE configuration found | |

## 5. Provider integration pattern today

There is no shared provider abstraction on the research side. Each downloader carries its own HTTP session, pacing, retry and parsing. Two patterns recur and are worth keeping:

- **Download, validate, promote, snapshot** as separate stages (`download_us_eod.py`).
- **Trust tiers.** Unknown sources default to LOW and land in `quarantine/`, which the engine cannot read (`s3_data_catalog.classify_source_trust`).

The v1 stack does have an abstraction (`services/data_ingestion/connectors/base.py`), but it is for streaming ticks and is not relevant to batch reference data.

## 6. Existing design intent

`architecture/data-platform-north-star.md` (vision, not implemented) already specifies the direction: raw then curated zones, a `SourceConnector` contract, ISIN as the stable key, `available_at` on every revisable fact, and DuckDB as the first query engine. The target architecture in document 07 adopts it and builds only the part FMP needs.

## 7. Constraints and technical debt

| # | Finding | Evidence | Why it matters for FMP |
|---|---|---|---|
| D1 | The lake is keyed by ticker. `isin` is null on the modern Bhavcopy path | `download_bhavcopy.py` line 349 (`df["isin"] = None`) | FMP data joins on ISIN. The join key is missing on our side |
| D2 | The symbol master is one current file with no history | `backtest-data/reference/symbol_map/equity_l.csv`, 2,392 rows against 3,710 lake symbols | Renamed and delisted symbols cannot be mapped |
| D3 | Two NSE lake roots. The factor-book configs read the legacy root | `configs/qe_delivery_book.yaml` (`lake_root: backtest-data/lake`); `qe.ai` pins `lake_v2/nse-cal-v1` | Which root a cross-check uses must be explicit |
| D4 | Corporate actions are inferred, not sourced. No dividends, no demergers, no rights issues | `nse-ca-v1.json`: 249 entries, kinds SPLIT_OR_BONUS and CONSOLIDATION only | FMP can validate splits; it does not supply demergers either |
| D5 | Lake files are iCloud-evicted | All 8 files for one symbol flagged dataless on 2026-12-21 | Any job that reads the lake stalls unless files are downloaded first |
| D6 | No scheduler, no retries beyond per-script loops | Downloaders are hand-run | Incremental FMP ingestion needs at least a documented cadence |
| D7 | One Parquet file per symbol per year; about 23,000 small files for NSE | `find` count | Fine for pandas per-symbol reads; slow for whole-market scans |
| D8 | The contract's `adj_factor` column is not in the local lake schema | `PARQUET_SCHEMA` in `download_bhavcopy.py` | Adjustment is done from the ledger at read time, not from a stored factor |
| D9 | Duplicate files from cloud sync (`"… 2.yaml"`, `"… 2.md"`) | `configs/`, `governance/`, `docs/architecture/` | Risk of editing the wrong copy |
