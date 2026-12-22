# 13 — Architecture Decision Records

Status: APPROVED by the operator 2026-12-21 and recorded in `memory/decisions.md` as ADR-044…053. ADR-053 still awaits the operator's note on FMP's licence terms.

Format per record: problem, evidence, decision, alternatives, trade-offs, cost, acceptance criteria.

---

## ADR-044 — FMP joins the existing lake as an additional provider

| | |
|---|---|
| Problem | An FMP Ultimate subscription is unused. The lake has prices only |
| Evidence | Doc 02 (no fundamentals, no sourced actions, no membership history); doc 05 (FMP access confirmed) |
| Decision | Integrate FMP into the existing `backtest-data` tree through new tables. No second lake. No existing file is modified |
| Alternatives | A separate FMP store; rejected because it duplicates Indian prices and splits identity |
| Trade-offs | New tables must fit the existing layout and trust model |
| Cost | None recurring |
| Acceptance | Existing snapshots verify unchanged after any FMP job |

## ADR-045 — Provider precedence is set per dataset

| | |
|---|---|
| Problem | No provider is best everywhere |
| Evidence | FMP matched Bhavcopy on 6 of 7 names and was wrong on RELIANCE; FMP has no Indian publication dates; FMP is the only source of US fundamentals |
| Decision | The precedence table in doc 07, section 5. NSE Bhavcopy stays the Indian price source. Zerodha stays the Indian intraday and streaming source. FMP is primary for US reference, actions, fundamentals and membership. Disagreements are reported, never auto-resolved |
| Alternatives | One global source of truth; rejected on the evidence |
| Trade-offs | Loaders must know which provider serves which dataset |
| Cost | None |
| Acceptance | The table is encoded in the provider dataset registry and tested |

## ADR-046 — FMP data is LOW trust until promoted per dataset

| | |
|---|---|
| Problem | FMP is a paid vendor, but the probe found wrong bars, a hidden adjustment, and missing dates |
| Evidence | Doc 05, section 4 |
| Decision | Raw FMP responses land in `quarantine/fmp/`. Each dataset has a registry entry with a trust state. Promotion to the lake requires a passing gate report and a named human approval. Indian fundamentals are `RESEARCH_ONLY` and not backtest-eligible |
| Alternatives | Classify FMP as HIGH because it is licensed; rejected on the evidence |
| Trade-offs | More steps before data is usable |
| Cost | None |
| Acceptance | Promotion without an approved registry entry is refused in code |

## ADR-047 — No PostgreSQL, no MinIO; files plus optional DuckDB

| | |
|---|---|
| Problem | The brief proposed PostgreSQL for metadata and MinIO for object storage |
| Evidence | Neither exists in the repository (doc 01, section 4). An earlier ADR rejected PostgreSQL for v1. Job volume is a few runs per week by one operator |
| Decision | Job state, checkpoints and the usage ledger are files. Storage is the local filesystem in the S3 key layout. DuckDB may be used as a read-only query library. Revisit when there is a second writer, a second machine, or a UI that needs queries |
| Alternatives | PostgreSQL for job tracking; SQLite; MinIO |
| Trade-offs | No SQL over job history except through DuckDB on the JSONL. No S3 API locally |
| Cost | None; avoids services to run and back up |
| Acceptance | Every job is resumable and auditable from files alone |

## ADR-048 — One provider contract; existing downloaders are left alone

| | |
|---|---|
| Problem | Eight downloaders each reimplement pacing, retries and manifests |
| Evidence | Doc 01, section 5 |
| Decision | A provider package with `plan`, `fetch`, `validate`, `curate`, as in doc 09. FMP is its first implementation. NSE and Zerodha downloaders are not migrated |
| Alternatives | A ninth standalone script; an ingestion framework; migrating everything first |
| Trade-offs | Two styles coexist for a while |
| Cost | The adapter stories in the roadmap |
| Acceptance | Doc 09, section 9 |

## ADR-049 — Instrument identity: ISIN plus venue, with validity dates

| | |
|---|---|
| Problem | The lake is keyed by ticker, `isin` is null from 2019, and there is no symbol history |
| Evidence | Doc 01 items D1 and D2. FMP's ISIN search resolved 7 of 7 test names |
| Decision | Add an instrument master (doc 08, section 2). Existing lake paths and files do not change; loaders join to the master. NSE's master is primary for Indian rows; FMP fills gaps |
| Alternatives | Rewrite the lake with ISIN populated; rejected because it changes every pinned snapshot |
| Trade-offs | A join at read time |
| Cost | Small |
| Acceptance | 100% of symbols in the corrected NSE lake and the US lake appear in the master; the share without an ISIN is reported |

## ADR-050 — Point-in-time: `available_at` with a quality tier; raw kept forever

| | |
|---|---|
| Problem | FMP is not a point-in-time database, and Indian statements have no publication date |
| Evidence | Doc 05, section 5; doc 11, section 3 |
| Decision | The rules in doc 11: derived `available_at`, five quality tiers, ineligible rows refused by default, revisions stored as rows, raw responses never deleted, periodic re-pull to measure revision |
| Alternatives | Use period end plus a fixed lag everywhere; rejected as the default because it hides the difference between known and guessed dates. Buy a point-in-time vendor; out of scope |
| Trade-offs | Indian fundamentals are unusable in backtests until NSE announcement dates are joined |
| Cost | Disk for raw retention (doc 12) |
| Acceptance | Doc 11, section 8 |

## ADR-051 — US prices from FMP go to a new versioned root

| | |
|---|---|
| Problem | FMP could replace the free Yahoo-sourced US prices, but the paths would collide with files that existing snapshots pin |
| Evidence | `lake_v2/nse-cal-v1` precedent; snapshot `ds-b9b110ac58d57cae` pins the current US lake |
| Decision | Write FMP US prices to `lake_v2/us-fmp-v1`. Existing books keep their root. Switching any book to the new root is a separate, human-approved config change with its own rebind procedure |
| Alternatives | Overwrite in place; rejected |
| Trade-offs | Two US roots coexist |
| Cost | About 1.4 GB of disk |
| Acceptance | The gate in doc 10, section 3.4 passes before any consumer reads the new root |

## ADR-052 — Delivery order: US first, India in support roles

| | |
|---|---|
| Problem | Where to spend the first effort |
| Evidence | Doc 06, section 2 |
| Decision | Adapter, then global reference and the instrument master, then US actions, membership and fundamentals, then US prices, then Indian splits and dividends, then Indian fundamentals as research-only |
| Alternatives | India first; rejected because the most valuable Indian dataset is blocked on publication dates |
| Trade-offs | Indian research gains come later |
| Cost | None |
| Acceptance | Each wave ends with a gate report and an approval |

## ADR-053 — Licence scope: personal research only until the terms are read

| | |
|---|---|
| Problem | The plan's licence terms could not be read by automated means |
| Evidence | Doc 04, section 1 |
| Decision | FMP data is used for personal research only. It is not displayed to others, redistributed, or committed to the repository. The operator reads the terms and records the outcome before any other use |
| Alternatives | Assume commercial use is allowed; rejected |
| Trade-offs | None for the current programme |
| Cost | None |
| Acceptance | A dated note of the terms as read by the operator is added to this record |

---

## Decisions explicitly not made here

- Whether the NSE factor books move from the legacy lake to the corrected lake.
- Whether `backtest-data/` moves out of the iCloud-synced folder.
- Whether a new calendar version is issued using FMP as corroboration for the 64 uncertain dates.
- Any change to strategy eligibility, paper trading or live trading.

Each of these changes research inputs or operator procedure and needs its own decision.
