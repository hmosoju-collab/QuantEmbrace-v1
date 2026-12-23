# 14 — Implementation Roadmap and Backlog

Status: architecture approved 2026-12-21 (milestone M1 reached; E07-S1 done). Stories are still proposed and are worked one at a time. Plane CE was not found in the repository, so the backlog is delivered here and as an import-ready CSV at `docs/fmp/backlog/fmp-backlog.csv`.

Working agreement: the operator implements; Claude specifies and reviews. One story at a time. Every wave ends with a report and stops for approval. Nothing here touches paper or live trading, and no strategy becomes eligible for anything as a result of this work.

## 1. Milestones

```mermaid
flowchart LR
  M0[M0 Discovery<br/>DONE] --> M1[M1 Architecture approved<br/>ADRs recorded]
  M1 --> M2[M2 Adapter ready<br/>no data ingested]
  M2 --> M3[M3 Reference + instrument master]
  M3 --> M4[M4 US actions, membership, fundamentals<br/>point-in-time loader]
  M4 --> M5[M5 US prices in new root<br/>gate decision]
  M3 --> M6[M6 India splits + dividends<br/>reconciled with ledger]
  M6 --> M7[M7 India fundamentals, research-only<br/>forward capture running]
  M4 --> M8[M8 Research integration]
```

| Milestone | Exit condition |
|---|---|
| M0 | Docs 01–06 and the probe results exist. Done |
| M1 | Operator approves docs 07–13; ADRs 044–053 recorded in `memory/decisions.md` |
| M2 | Adapter passes its tests with a fake transport; a 20-call live smoke run matches its plan |
| M3 | Instrument master covers every lake symbol; reference tables promoted |
| M4 | US corporate actions, S&P 500 membership and statements promoted; loader returns correct versions by date |
| M5 | US price gate report approved or rejected |
| M6 | Indian splits and dividends table promoted with a reconciliation report |
| M7 | Indian statements ingested as research-only; quarterly forward capture documented |
| M8 | `qe` loaders exist behind tests; the `qe.ai` fundamentals tool decision is made |

## 2. Epics

| Epic | Title | State | Stories |
|---|---|---|---|
| EPIC-01 | Existing QuantEmbrace Data Lake Discovery | Done | Doc 01 |
| EPIC-02 | Existing Provider and Dataset Inventory | Done | Doc 02 |
| EPIC-03 | Existing Data Quality and Coverage Assessment | Partial | E03-S1, E03-S2 |
| EPIC-04 | FMP Ultimate Capability Research | Done, one follow-up | Doc 04; E04-S1 |
| EPIC-05 | FMP Subscription and Endpoint Verification | Done, follow-ups | Doc 05; E05-S1, E05-S2, E05-S3 |
| EPIC-06 | India and US Provider Gap Analysis | Done | Doc 06 |
| EPIC-07 | Target Multi-Provider Architecture | Done 2026-12-21 | E07-S1 |
| EPIC-08 | Canonical Financial Data Model | Proposed | E08-S1, E08-S2 |
| EPIC-09 | FMP Provider Adapter | Proposed | E09-S1 … E09-S5 |
| EPIC-10 | FMP Historical Data Integration | Proposed | E10-S1, E10-S2 |
| EPIC-11 | FMP Fundamentals Integration | Proposed | E11-S1 … E11-S4 |
| EPIC-12 | FMP Corporate Actions and Reference Data | Proposed | E12-S1, E12-S2, E12-S3 |
| EPIC-13 | FMP Institutional, ETF and Research Data | Deferred | E13-S1, E13-S2 |
| EPIC-14 | Incremental Ingestion and Data Quality | Proposed | E14-S1, E14-S2 |
| EPIC-15 | Point-in-Time Data Integrity | Proposed | E15-S1, E15-S2, E15-S3 |
| EPIC-16 | QuantEmbrace Research and Backtesting Integration | Proposed | E16-S1, E16-S2, E16-S3 |
| EPIC-17 | Monitoring, Cost and Operations | Proposed | E17-S1 … E17-S4 |

## 3. Story list

| ID | Story | Milestone | Depends on |
|---|---|---|---|
| E07-S1 | **Done 2026-12-21.** Approve the architecture; record ADRs; update `architecture/system_design.md` and `CLAUDE.md` pointers | M1 | — |
| E04-S1 | **Open — operator action.** Operator reads FMP's licence terms and records the outcome in ADR-053 | M1 | — |
| E09-S1 | **Done 2026-12-21 (approved).** Provider package skeleton and transport, lifted from the probe | M2 | E07-S1 |
| E09-S2 | **Done 2026-12-21 (approved).** Endpoint catalog, paging and row-cap handling | M2 | E09-S1 |
| E09-S3 | **Done 2026-12-21 (approved).** Budget caps, usage ledger, pre-flight ceiling check | M2 | E09-S1 |
| E09-S4 | **Done — approved by the operator 2026-12-21** (live smoke run: 20 calls, 57 KB, 0.92x the estimate, resume sent 0). CLI `plan` and `fetch` with checkpoint and resume | M2 | E09-S2, E09-S3 |
| E09-S5 | **Done — approved by the operator 2026-12-21.** `validate`, `promote`, dataset registry gate, `snapshot`. No curator is registered yet, so `promote` refuses every dataset today | M2 | E09-S4 |
| E05-S1 | **Done — approved by the operator 2026-12-21** (294 calls, 12.0 MB; results in doc 05 section 10). Probe follow-ups: Indian delisted and symbol-change depth, price depth before 2006, a true BSE-only name, India VIX, economic indicators | M2 | E09-S4 |
| E08-S1 | **Done — approved by the operator 2026-12-21.** Instrument master schema and builder from the NSE master and lake symbol names (no FMP yet). Built: 3,809 rows covering all 7,246 `symbol=` directories, 2,384 with an ISIN; build `4c8ded2a2ffbda52`, snapshot `ds-3e790d7f29ee01ea`; report `docs/fmp/evidence/E08-S1-instrument-master-coverage.md` | M3 | E07-S1 |
| E12-S1 | **Done — approved by the operator 2026-12-22** (`profile_bulk` promoted, enriched instrument master `b282c18839900634`, commit 4bbfb82). **Built 2026-12-22; awaiting operator review.** Wave 1 fetched (192 calls, 142 MB, nine datasets PASS, quarantine); curator `profile_bulk` and the enrichment built; real preview: NSE ISIN coverage 64.3% → 66.4%, US 0 → 100%, 0 master values replaced, 18 conflicts kept as ours (`evidence/E12-S1-enrichment-preview.md`). **Promoted 2026-12-22** (approved by Hari Mosoju; registry entry written by Claude at the operator's instruction): `lake/reference/fmp_profiles` build `9890871900372f68` (96,779 profiles, snapshot `ds-26849f010ebb2d5f`); enriched instrument master build `b282c18839900634` (snapshot `ds-62e9c6a1dc9a2677`, `evidence/E12-S1-enriched-build.md`), identical to the preview. Both not backtest-eligible. No `qe` consumer reads them yet. Global reference ingest (Wave 1) and FMP enrichment of the instrument master | M3 | E09-S5, E08-S1 |
| E08-S2 | **Built 2026-12-22; awaiting operator review.** Corporate actions now schema 2 with `action_seq` (ADR-054); `earnings_events` added; FUNDAMENTALS enforces `available_at` after `period_end`. **Built 2026-12-22; awaiting operator review** (`services/backtesting/reference_tables.py`; decisions in doc 08). Schemas and schema tests for corporate actions, index membership, fundamentals | M4 | E08-S1 |
| E12-S2 | **Built 2026-12-22; approved and promoted 2026-12-22 (see `evidence/E-promotion-2026-12-22.md`)** (curators `curators_reference.py`, `curators_actions.py`; evidence `docs/fmp/evidence/E12-S2-*`). US corporate actions, earnings dates, S&P 500 membership | M4 | E12-S1, E08-S2 |
| E15-S1 | **Built 2026-12-22; awaiting operator review** (`services/backtesting/pit.py`; evidence `E15-S1-available-at-rules.md`). `available_at` rules and tests | M4 | E08-S2 |
| E11-S1 | **Built 2026-12-22; approved and promoted 2026-12-22 (see `evidence/E-promotion-2026-12-22.md`)** (`curators_fundamentals.py`; as-reported check, no curator by design). US statements ingest and curation, with as-reported | M4 | E12-S1, E15-S1 |
| E15-S2 | **Built 2026-12-22; awaiting operator review** (one build = one observation; revisions numbered at load; `compare_fundamentals_pulls.py`). Revision capture: `values_hash`, `revision`, re-pull comparison | M4 | E11-S1 |
| E11-S2 | **Built 2026-12-22; awaiting operator review** (`services/backtesting/fundamentals_loader.py`, fails closed). Point-in-time fundamentals loader | M4 | E15-S1, E11-S1 |
| E15-S3 | **Built 2026-12-22; awaiting operator review** (`services/backtesting/us_universe.py`, US instrument extension `instrument_us.py`; evidence `E15-S3-us-universe-coverage.md`). Survivorship-free US universe loader from membership and delisted data | M4 | E12-S2 |
| E05-S2 | **Not yet due.** 30-day re-pull of the probe's RELIANCE and AAPL statements (due about 2027-01-20) | M4 | E09-S4 |
| E10-S1 | **Built 2026-12-22; gate FAIL (all five gates) — recommendation: do not approve** (`fmp_price_gate.py`, `curators_prices.py`; evidence `E10-S1-us-price-gate.md`). US price backfill into `lake_v2/us-fmp-v1` and its gate report | M5 | E12-S2 |
| E12-S3 | **Built; promoted 2026-12-22 as RESEARCH_ONLY; reconciliation FAIL** (87.8% of HIGH events vs 90%; ledger v1 found incomplete; evidence `E12-S3-reconciliation.md`). Indian splits and dividends; reconciliation report against ledger v1 | M6 | E12-S1, E08-S2 |
| E10-S2 | **Built 2026-12-22; one date only** (`eod-bulk` HTTP 429 after the first call); DISAGREES 98.04% (`fmp_nse_crosscheck.py`). Daily `eod-bulk` cross-check for NSE with a disagreement report | M6 | E09-S5 |
| E03-S1 | **Done 2026-12-22; awaiting operator review** (`lake_quality_scan.py`; findings F1–F12). Full local quality scan of both NSE roots and the US lake | M6 | operator decision on iCloud download |
| E03-S2 | **Done 2026-12-22; calendar v2 proposed, not issued** (`nse_calendar_investigation.py`). Investigate the 2019 missing weekdays and the shared mismatch dates; propose a calendar v2 if warranted | M6 | E03-S1, E10-S2 |
| E11-S3 | **Built; promoted 2026-12-22 as RESEARCH_ONLY; bulk capture not fetched** (HTTP 429). Indian statements as research-only; quarterly forward bulk capture | M7 | E11-S1 |
| E11-S4 | **Built 2026-12-22; awaiting operator review** (`announcement_dates.py`; join applied at load time; history partial). Indian results announcement dates from NSE (existing script) and the join that upgrades rows to `ANNOUNCED` | M7 | E11-S3 |
| E16-S1 | **Built 2026-12-22; awaiting operator review** (`qe/data/fundamentals.py`, `qe/data/universe.py`, `qe/data/pinned_build.py`; snapshot-pinned, fail closed, parity with the research loaders; wired into nothing). `qe` loaders: fundamentals panel and universe, snapshot-pinned | M8 | E11-S2, E15-S3 |
| E16-S2 | **Decided 2026-12-22 (operator approval of the memo's recommendation):** O4 is the design; O1 (UNAVAILABLE) stays in force until the memo's three triggers hold. Implementation `[PLANNED — not yet implemented]`. Decision and, if approved, implementation of a `qe.ai` fundamentals tool in place of UNAVAILABLE | M8 | E16-S1 |
| E16-S3 | **BLOCKED by its own pre-registration** (E10-S1 gate FAIL; not run on other data). Pre-registered rerun of the US cross-sectional momentum survivorship test on the delisted-inclusive universe | M8 | E10-S1, E15-S3 |
| E14-S1 | **Built 2026-12-22; awaiting operator review** (`fmp_ingest.py refresh-plan`, `providers/refresh.py`). Refresh cadence and commands per dataset | M8 | E09-S5 |
| E14-S2 | **Built 2026-12-22; awaiting operator review** (`fmp_disagreement_report.py`). Standing provider-disagreement report | M8 | E10-S2, E12-S3 |
| E17-S1 | **Built 2026-12-22; awaiting operator review** (`fmp_ingest.py usage [--days N] [--json]`). Usage report command over the ledger | M2 | E09-S3 |
| E17-S2 | **Written 2026-12-22; awaiting operator review** (`docs/runbooks/fmp-ingestion-runbook.md`). Operator runbook `docs/runbooks/fmp-ingestion-runbook.md` | M3 | E09-S5 |
| E17-S3 | **Built 2026-12-22; awaiting operator review** (`services/backtesting/eviction.py`, wired into validate, promote, snapshot and the instrument master; `--hydrate`). The decision on moving `backtest-data/` is still the operator's. iCloud eviction pre-flight in every lake-reading job; decision on moving `backtest-data/` | M3 | — |
| E17-S4 | **Built 2026-12-22; awaiting operator review** (`scripts/backtest/fmp_backup.py backup|verify`). Offline backup of raw data | M4 | — |
| E13-S1 | Transcripts on demand through the existing corpus pipeline | Deferred | E16-S2 |
| E13-S2 | ETF holdings for the US ETF universe | Deferred | E12-S1 |
| E05-S3 | WebSocket verification | Deferred | — |

## 4. Detailed stories for M1–M3

Later stories are detailed when their milestone is approved, so the detail reflects what the earlier waves found.

### E07-S1 — Approve the architecture and record decisions

| | |
|---|---|
| Description | Review docs 07–13. Record ADR-044 to ADR-053, amended as decided, in `memory/decisions.md`. Add a pointer in `architecture/system_design.md` and `CLAUDE.md` |
| Value | Nothing can be built until this is settled |
| Specification | Text changes only |
| Dependencies | None |
| Acceptance criteria | Each ADR is marked accepted, amended or rejected with a date. The docs' status lines are updated |
| Tests | None |
| Evidence | The diff of `memory/decisions.md` |
| Done when | Merged by the operator |

### E09-S1 — Provider package skeleton and transport

| | |
|---|---|
| Description | Create the provider package with the contract from doc 09 and move the probe's transport, redaction and key loading into it |
| Value | One tested place for network behaviour |
| Specification | Header auth; host pin; redirects refused; gzip handled; byte cap per response; key scrubbed from bodies; up to 3 attempts on timeout or 5xx with backoff; no retry on 4xx; stop on 429. Standard library only |
| Dependencies | E07-S1 |
| Acceptance criteria | The probe script imports the transport from the package and its self-test still passes. No test contacts FMP |
| Tests | Fake transport and a loopback HTTP server: gzip, cap, 402 body, 302 refused, 429 stop, echo-the-key scrub, retry counts |
| Evidence | Test output; a directory scan showing no key string |
| Done when | Tests pass, ruff is clean, reviewed |

### E09-S2 — Endpoint catalog, paging and row caps

| | |
|---|---|
| Description | A TOML catalog of datasets and a paging layer (TOML instead of YAML: approved 2026-12-21, keeps the package standard-library-only) |
| Value | Prevents silently truncated history |
| Specification | Per dataset: path, parameters, paging style (none, page number, date window), known row cap, required fields, content type. Date-window paging walks backwards until a response is below the cap or empty. A response at exactly the cap with no further page is flagged incomplete |
| Dependencies | E09-S1 |
| Acceptance criteria | A fixture with 12,000 daily bars is retrieved completely in three windows. A 4,000-row calendar fixture is flagged incomplete |
| Tests | Paging over fixtures; cap equality; empty final page |
| Evidence | Test output |
| Done when | Tests pass, reviewed |

### E09-S3 — Budgets and the usage ledger

| | |
|---|---|
| Description | Per-job caps and a persistent ledger of bytes and calls |
| Value | FMP returns no usage headers; this is the only way to know consumption |
| Specification | Append-only `governance/providers/fmp-usage.jsonl` with timestamp, dataset, wire bytes, decoded bytes. A function returns the trailing-30-day totals. `fetch` refuses to start if plan estimate plus trailing total exceeds the ceiling (default 75 GB decoded) |
| Dependencies | E09-S1 |
| Acceptance criteria | Ledger totals equal the sum of manifest sizes for a test run. A job over the ceiling is refused with a clear message |
| Tests | Ledger arithmetic across a 30-day boundary; refusal path; hard stop mid-job |
| Evidence | Test output |
| Done when | Tests pass, reviewed |

### E09-S4 — CLI `plan` and `fetch`

| | |
|---|---|
| Description | Operator command that expands a dataset and universe into requests, prints the estimate, and fetches with resume |
| Value | The operator sees cost before spending it |
| Specification | `plan` makes no network call. `fetch` writes to `quarantine/fmp/dataset=<name>/ingest_date=<date>/` with a manifest line per request. A request whose hash file exists is skipped. A lock file prevents two jobs |
| Dependencies | E09-S2, E09-S3 |
| Acceptance criteria | A job killed midway and rerun makes no duplicate request. Live smoke run: 20 calls, actual bytes within 1.5× of the plan |
| Tests | Resume with a fake transport; lock contention |
| Evidence | Manifest from the smoke run; ledger entry |
| Done when | Tests pass; smoke run approved by the operator before it is made |

### E09-S5 — `validate`, `promote`, registry gate, `snapshot`

| | |
|---|---|
| Description | The second half of the pipeline and the human gate |
| Value | Nothing reaches the lake without a report and an approval |
| Specification | `validate` runs schema and dataset checks and writes markdown and JSON reports. `promote` reads `governance/providers/fmp-datasets.toml` (TOML, as for the catalog) and refuses unless the dataset is approved for that ingest's gate report (path and SHA-256). It writes a new build directory and never touches an existing one. `snapshot` calls `qe.data.snapshot.create_snapshot` |
| Dependencies | E09-S4 |
| Acceptance criteria | Promotion without approval exits non-zero and writes nothing. Existing snapshots verify unchanged after a promote |
| Tests | Refusal path; idempotent promote; snapshot verification |
| Evidence | Gate report from a fixture dataset |
| Done when | Tests pass, reviewed |

### E05-S1 — Probe follow-ups

| | |
|---|---|
| Description | Close the items in doc 05, section 7 using the new CLI |
| Value | Removes the remaining unknowns before Wave 1 is sized |
| Specification | Page `delisted-companies` and `symbol-change` to the end, counting Indian rows and the date range. Fetch pre-2006 price windows for RELIANCE, INFY and IBM. Find a genuinely BSE-only name by ISIN absence across pages. Resolve India VIX and the economic-indicators parameter. Budget: 700 calls, 150 MB |
| Dependencies | E09-S4 |
| Acceptance criteria | Each item in doc 05 section 7, except WebSocket and licence, has a result. Doc 05 is updated |
| Tests | None beyond the CLI's own |
| Evidence | The ingest directory and the updated doc |
| Done when | Doc 05 updated and reviewed |

### E08-S1 — Instrument master from existing data

| | |
|---|---|
| Description | Build `lake/reference/instruments/` from `equity_l.csv`, lake directory names and `us_universe.json`, before any FMP data |
| Value | Establishes identity on our own evidence first, so FMP enriches it instead of defining it |
| Specification | Schema in doc 08, section 2. One row per symbol with validity from first to last lake bar. Symbols absent from the NSE master get a null ISIN and are counted. Reads directory names only; no Parquet contents needed |
| Dependencies | E07-S1 |
| Acceptance criteria | Every `symbol=` directory in both NSE roots and the US lake has a row. A report gives counts with and without ISIN. No lake file is modified |
| Tests | Builder on a small synthetic tree; duplicate-key failure; schema-version check |
| Evidence | The coverage report; snapshot of the new table |
| Done when | Tests pass; report reviewed |

### E12-S1 — Global reference ingest and enrichment

| | |
|---|---|
| Description | Run Wave 1 and add FMP's ISIN, sector, industry and BSE cross-listing to the instrument master |
| Value | Fills the missing join key and gives the first FMP-derived table |
| Specification | Datasets and sizes in doc 10, section 3.1. Matching order for Indian rows: ISIN where we have one, then exact symbol on the NSE venue. A fuzzy name match is never used. Conflicts between our ISIN and FMP's are reported, and ours is kept |
| Dependencies | E09-S5, E08-S1 |
| Acceptance criteria | Share of NSE lake symbols with an ISIN rises and is reported before and after. Zero rows where an FMP value replaced an NSE-master value. Wave totals within 1.5× of plan |
| Tests | Matching rules on fixtures including a renamed symbol and a conflicting ISIN |
| Evidence | Gate report; before-and-after coverage table; usage ledger |
| Done when | Operator approves the registry entry and the table is promoted |

### E17-S3 — iCloud eviction pre-flight

| | |
|---|---|
| Description | A shared check that lists evicted files a job needs and stops, with an explicit flag to download them |
| Value | Removes the most common cause of stalled runs |
| Specification | Reuse the check in the probe's `crosscheck`. Add it to the new loaders and the validators. Record the operator's decision on moving `backtest-data/` out of the synced folder |
| Dependencies | None |
| Acceptance criteria | A job pointed at evicted files exits with the list instead of hanging |
| Tests | Flag detection with a patched `stat` |
| Evidence | Test output |
| Done when | Tests pass; decision recorded |

## 5. Definition of done for any story

- Code and tests merged by the operator; `qe` test suite unchanged and green.
- No secret in any file, log or commit.
- No existing lake file modified; existing snapshots verify.
- A report or test output attached as evidence.
- Docs updated where behaviour or operator steps changed.
- Nothing in the change alters paper or live trading behaviour.

## 6. Risks to the plan

| Risk | Response |
|---|---|
| The licence turns out to forbid a planned use | E04-S1 runs first; scope is already personal research |
| Indian delisted data is shallow | E05-S1 finds out before the instrument master depends on it |
| US price gate fails on rounding | The US programme keeps its current lake; the other waves do not depend on FMP prices |
| Revision frequency is high | E05-S2 measures it; fundamentals backtests then restrict to as-reported periods |
| Effort drifts into platform building | Each wave must name the study it unblocks before it starts |
