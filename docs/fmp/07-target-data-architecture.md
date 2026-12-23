# 07 — Target Data Architecture

Status: APPROVED by the operator 2026-12-21 (ADR-044…053 in `memory/decisions.md`). Design only — nothing here is built.

## 1. Summary

Add FMP as one more provider to the lake that already exists. Keep every current path, schema, snapshot and consumer contract. Add a small provider layer, a raw landing area for FMP, an instrument master, and three new curated tables. Add nothing that runs as a service.

This is the first slice of `architecture/data-platform-north-star.md`, sized to what FMP needs. Where that document and this one differ, this one is the nearer-term plan and says so.

## 2. Principles

1. One lake. FMP data goes into new tables beside the existing ones, never into existing files.
2. Provider precedence is decided per dataset, not globally.
3. Raw responses are immutable. Corrections are new pulls.
4. Every curated row says where it came from and when we learned it.
5. A dataset is engine-readable only after it passes a written gate.
6. Local-first. No new recurring cost. The layout stays S3-portable.
7. Research remains advisory. Nothing here changes paper or live trading behaviour or strategy eligibility.

## 3. Target picture

```mermaid
flowchart TB
  subgraph P[Providers]
    NSE[NSE archives]
    KITE[Zerodha]
    FMP[FMP stable API]
    FUT[future provider]
  end

  subgraph A[Provider layer — new, library code + operator CLI]
    AD[Provider adapters<br/>catalog · pacing · paging · budget ledger]
  end

  subgraph B[Bronze — verbatim, immutable]
    R1[raw/bhavcopy, raw/fo_*, raw/nse_announcements<br/>existing, unchanged]
    R2[quarantine/us_eod<br/>existing, unchanged]
    R3[quarantine/fmp/dataset=/ingest_date=<br/>NEW]
  end

  subgraph S[Silver — canonical Parquet]
    S1[lake + lake_v2 ohlcv, options, futures<br/>existing, unchanged]
    S2[lake/reference/instruments<br/>NEW]
    S3[lake/reference/corporate_actions<br/>NEW]
    S4[lake/reference/index_membership<br/>NEW]
    S5[lake/fundamentals<br/>NEW]
    S6[lake_v2/us-fmp-v1/ohlcv<br/>NEW root, only if the gate passes]
  end

  subgraph G[Gold — computed at read time]
    G1[adjusted and total-return prices]
    G2[point-in-time fundamentals panel]
    G3[point-in-time universes]
  end

  subgraph C[Consumers — existing]
    QE[qe study / paper]
    AI[qe.ai research]
    ST[study scripts]
  end

  GOV[governance/<br/>calendar · CA ledger · provider dataset registry NEW · usage ledger NEW]
  SNAP[_snapshots — existing mechanism]

  NSE --> R1
  KITE --> S1
  FMP --> AD --> R3
  FUT -.-> AD
  R1 --> S1
  R2 --> S1
  R3 -->|validate + promote| S2 & S3 & S4 & S5 & S6
  S1 & S2 & S3 & S4 & S5 & S6 --> SNAP
  S1 & S2 & S3 --> G1
  S2 & S5 --> G2
  S2 & S4 --> G3
  G1 & G2 & G3 --> QE & AI & ST
  GOV --- AD
  GOV --- G1
```

## 4. Logical layers mapped to physical paths

Nothing existing moves. The layer names are labels on paths that mostly already exist.

| Layer | Meaning | Existing paths | New paths |
|---|---|---|---|
| Bronze | Provider bytes as received, plus a manifest | `raw/bhavcopy`, `raw/fo_bhavcopy`, `raw/fo_futures`, `raw/nse_announcements`, `raw/zerodha_*`, `quarantine/us_eod` | `quarantine/fmp/dataset=<name>/ingest_date=<date>/` |
| Silver | Canonical, typed, provider-tagged Parquet | `lake/ohlcv`, `lake/options`, `lake/futures`, `lake_v2/nse-cal-v1/ohlcv` | `lake/reference/instruments`, `lake/reference/corporate_actions`, `lake/reference/index_membership`, `lake/fundamentals`, `lake_v2/us-fmp-v1/ohlcv` |
| Gold | Strategy-ready views | Computed in `qe/data/panel.py` and the CA tool | New read-time loaders; no stored gold tables at first |
| Governance | Versioned decisions about data | `governance/calendars`, `governance/corporate_actions` | `governance/providers/fmp-datasets.toml`, `governance/providers/fmp-usage.jsonl` |

Why FMP lands under `quarantine/`: the existing catalogue treats any source it does not know as LOW trust and routes it to quarantine (`s3_data_catalog.classify_source_trust`), and the Yahoo data set the precedent. FMP stays there as raw; promotion builds curated tables from it without moving the raw bytes.

Why US prices get a new root instead of new files under `lake/ohlcv/market=US`: the paths would collide with the Yahoo-sourced files that existing snapshots pin. The corrected NSE lake set the precedent of a new versioned root (`lake_v2/nse-cal-v1`).

## 5. Provider precedence

| Dataset | Primary | Secondary | FMP's role |
|---|---|---|---|
| NSE daily prices | NSE Bhavcopy | — | Cross-check only |
| NSE session calendar | Calendar derived from Bhavcopy | BSE calendar note, FMP bars | Corroboration for uncertain dates |
| NSE intraday, real-time | Zerodha | — | None |
| NSE instrument identity | NSE equity master | FMP profile | Fills missing ISIN, adds sector and BSE cross-listing |
| NSE splits and bonuses | Detector ledger | FMP `splits` | Second source; disagreements are flagged, not auto-resolved |
| NSE dividends | FMP | — | Primary, flagged as single-source |
| Indian fundamentals | FMP (values) + NSE announcements (dates) | — | Values only; research-only until dates are joined |
| US daily prices | Yahoo-sourced lake (current books) | FMP (new root) | Replacement candidate behind a gate |
| US reference, corporate actions, fundamentals, membership | FMP | SEC data where a check is cheap | Primary |

A disagreement between primary and secondary is recorded in a report. It never changes the primary automatically.

## 6. Technology choices

| Need | Choice | Already in repo? | Alternatives considered | Why |
|---|---|---|---|---|
| Ingestion language | Python, standard library HTTP | Yes | `requests`, `httpx` | The probe showed the standard library is enough; no new dependency in the system interpreter |
| Analytical storage | Parquet, Hive-style partitions | Yes | — | Existing lake format |
| Processing | pandas + pyarrow | Yes | Polars | No workload needs Polars yet; switching buys nothing today |
| Ad hoc query | DuckDB as an optional, read-only library over the Parquet files | No | Keep pandas only | Whole-market scans over ~23,000 small files are awkward in pandas. DuckDB adds no service and no stored state. Optional: nothing depends on it |
| Job tracking, usage ledger | JSON and JSONL files under the ingest directory and `governance/` | Yes (pattern) | PostgreSQL, SQLite | One operator, one machine, a few jobs a week. A database adds a service to run and back up for no present benefit |
| Operational database | None added | — | PostgreSQL | No consumer needs one. The brief assumed PostgreSQL exists; it does not, and an ADR already rejected it for v1 |
| Object storage | Local filesystem in the S3 key layout | Yes | MinIO | MinIO emulates S3 for code that needs an S3 endpoint. This code reads files; the layout is already portable |
| Future cloud target | S3, same keys | Designed | — | `aws s3 sync` of the tree is the migration |
| Scheduling | Operator-run CLI, with a documented cadence | Yes (pattern) | cron/launchd, Airflow | Add launchd only when the cadence is proven and boring |
| Streaming | None added | Kafka exists in v1 | — | Out of scope |

Explicitly not introduced: Kafka for research, Spark, Kubernetes, Airflow, PostgreSQL, MinIO, Iceberg. Iceberg remains the North Star's long-term table format; it is not needed to add FMP.

## 7. What changes for existing code

| Component | Change |
|---|---|
| `qe/data/lake.py`, `panel.py`, `snapshot.py` | None |
| Existing configs and snapshots | None |
| Existing downloaders | None |
| `s3_data_catalog.classify_source_trust` | None; FMP is intentionally left as an unknown, LOW source until a dataset is promoted |
| `qe/ai/tools/unavailable.py` | Later, and only after its own approval: a fundamentals tool that reads the new table |
| New | Provider package, FMP adapter, operator CLI, three loaders, governance files |

## 8. Recommendation record

| Field | Content |
|---|---|
| Problem | The platform has prices only, a ticker-keyed lake with no ISIN history, a survivorship-selected US universe, and no fundamentals. An FMP Ultimate subscription is paid for and unused |
| Evidence | Docs 01–03 (as-is), doc 05 (393-call probe with lake cross-checks) |
| Proposed solution | Sections 3–7 above |
| Alternatives | (a) A separate FMP lake: rejected, it duplicates Indian data and splits identity. (b) PostgreSQL + MinIO stack: rejected, services without a consumer. (c) Iceberg now: deferred, no second writer or scale need. (d) Use FMP as the Indian price source: rejected on evidence (RELIANCE factor, wrong bars, no delivery data) |
| Trade-offs | File-based job state is not queryable with SQL except through DuckDB. Small-file layout stays. Indian fundamentals stay research-only |
| Cost | No new recurring cost. Local disk grows by an estimated 4–5 GB across the first six waves (doc 12) |
| Acceptance criteria | Existing snapshots still verify after every FMP job. No file under existing lake paths is modified. Every promoted table has a gate report. `qe` test suite unchanged and green |

## 9. Out of scope

Live trading, broker execution, strategy promotion, changing which lake the factor books read, the v1 stack, and AWS deployment.
