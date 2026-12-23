# Centralized Platform — Discovery Gaps and Unresolved Decisions (QuantEmbrace side)

_Discovery date: 2026-12-23 · Companion to `QUANTEMBRACE_CENTRALIZED_MARKET_DATA_PLATFORM_HANDOFF.md`._

Every gap found during discovery that the centralized market-data platform architect must investigate or get decided. Nothing here is filled with an assumption. Kinds: **IMPL** missing implementation · **DOC** missing documentation · **EXT** unverified external capability · **DECISION** architectural decision not yet made · **DEBT** technical debt · **FUTURE** future requirement. "Owner" names who can close it: operator (the QuantEmbrace owner), architect (the platform designer), or AEI (needs the other handoff).

---

## 1. Storage, hosting and operations

| # | Gap | Kind | Evidence | Owner | Why it matters |
|---|---|---|---|---|---|
| G1 | `backtest-data/` lives in an iCloud-synced folder; files are evicted and readers stall; duplicates `* 2.*` appear | DEBT / DECISION | memory `icloud_lake_eviction`; `services/backtesting/eviction.py`; `docs/architecture/icloud-cleanup-plan.md`; ADR-044 "explicitly not decided" | operator | Any platform storage must be off iCloud; migration needs a hydrated, verified copy |
| G2 | No always-on host; the engine and all ingestion run on a laptop | DECISION | `ecosystem-integration-report-2026-12.md` §10.1 (EC2 + Elastic IP vs home mini-PC) | operator | Scheduling and freshness guarantees need a host |
| G3 | No scheduler for the research plane; cadence stalled since 2026-07-15 | IMPL | `remaining-tasks.md` QE-OPS-001; `qe-operator-runbook.md` | operator, architect | The brief names Airflow; AEI already runs Airflow 3.3.2 locally |
| G4 | No alerting for missed cadence, stale lake, gate FAIL, snapshot verification failure | IMPL | §6.7 of the handoff | architect | Exception-only operation requires it |
| G5 | Whether any AWS environment has been applied is unknown; Terraform exists for dev, staging, prod, backtest | DOC | `infra/terraform/`; ecosystem report §2.2 "never applied"; `infra-discovery-report.md` blockers | operator | Platform may or may not inherit live AWS resources |
| G6 | Two interpreters: standard-library `python3` for FMP plan/fetch/validate; pyenv 3.11.8 with pyarrow for promote, snapshot, builds | DEBT | `fmp-ingestion-runbook.md` §2 | architect | A platform runtime must unify or document this |
| G7 | `exchange_calendars`, `requests`, `curl_cffi` are used by scripts but absent from requirements files | DEBT | `lake_quality_scan.py`, `build_nse_calendar_v2.py`, `download_us_eod.py`; `services/requirements.txt` | operator | Reproducible environments |
| G8 | Backup covers raw FMP, ledger and registry only; lake roots rely on iCloud; no restore command | IMPL | `fmp_backup.py` docstring; runbook §11 | architect | Platform backup and restore policy |

## 2. Lake content defects to carry or fix

| # | Gap | Kind | Evidence | Owner | Why it matters |
|---|---|---|---|---|---|
| G9 | Legacy NSE root has 80 holiday dates of stale rows and no bars 2019-01-01 → 2019-08-22; **the NSE factor books read this root** | DEBT / DECISION | E03-S1 F2, F4; `configs/qe_delivery_book.yaml` `lake_root` | operator | Switching the books changes config hashes (ADR-042) and restarts the paper clock; the platform must serve the legacy bytes unchanged until then |
| G10 | 24 sessions 2019-08-26 → 09-30 missing in both NSE roots; no raw files exist | DEBT | E03-S1 F3; E03-S2 | operator | A refetch into a new root was named as the fix; not done |
| G11 | Special weekend sessions (Budget Saturdays, Muhurat, 2024 Saturdays) absent from the corrected lake; data sits in quarantined files | DEBT | E03-S1 F6; `nse-calendar-implementation-2026.md` §H3 | operator | Needs calendar v2 adoption and a corrected lake rebuild |
| G12 | Only the EQ series is kept; BE/BZ/SM/ST periods vanish (321k symbol-sessions) | DEBT / DECISION | E03-S1 F7; E10-S2 symbol join | architect, operator | Universe completeness for a shared platform; series semantics must be decided |
| G13 | ISIN null on all 2019+ NSE rows and all US rows; joins go through the instrument master with YEAR precision for most NSE rows | DEBT | E03-S1 F8; E08-S1 | architect | Security master must provide day-precision validity from a source with history |
| G14 | NSE refresh rewrites current-year partitions in place; 7 NSE snapshots stopped verifying | DEBT | E03-S1 F10; `data-refresh-preflight.md` §2 | architect | Immutable versions per refresh; decide what to do with the broken manifests (they are honest history) |
| G15 | `reference/us_universe.json` holds 3 symbols; left stale because the instrument master records its hash | DEBT | E03-S1-us-restore §3; E08-S1 | operator | A new master build would need a corrected file |
| G16 | INDIAVIX and NIFTY50 end 2025-12-31; refresh needs real Zerodha credentials and an interactive login | DECISION | `data-refresh-preflight.md` §4 | operator | Regime evidence for `qe.ai`; platform's Zerodha adapter and credential handling |
| G17 | Intraday coverage unreconciled: doc 02 says 46 symbols; 229 `symbol=` directories carry `interval=1m` | DOC | `docs/fmp/02` §2 vs `ls` count 2026-12-23 | architect | Inventory before migration |
| G18 | Options and futures chain schemas exist only in scripts | DOC | `download_fo_bhavcopy.py`, `download_fo_futures.py` | architect | Decide whether the platform owns derivatives data at all |
| G19 | About 49,000 small Parquet files (one per symbol-year); FMP US price curator would add 1,500 symbols × up to 40 years | DEBT / DECISION | `docs/fmp/01` D7; `docs/fmp/12` §8 | architect | File layout, compaction or table format |

## 3. Calendars and corporate actions

| # | Gap | Kind | Evidence | Owner | Why it matters |
|---|---|---|---|---|---|
| G20 | No NYSE calendar in the repository; US sessions inferred from data; `pit.py` uses a weekday rule | IMPL | E15-S1 §3; ecosystem report §3.2 | architect | US fail-closed rule parity with NSE |
| G21 | Calendar v2 built, not adopted; governance question whether FMP may locate a session NSE's PREV_CLOSE proves (29 sessions stay UNVERIFIED/UNKNOWN) | DECISION | `E03-S2-calendar-v2.md` open questions | operator | Which calendar version the platform serves |
| G22 | No authoritative NSE holiday list consulted for v1 or v2; `holidays-by-exchange` on FMP covers one year only | EXT / DECISION | `nse-calendar-implementation-2026.md` §H1; `docs/fmp/05` | architect | Source for an authoritative calendar |
| G23 | Corporate-action ledger v1 incomplete (87.8% of HIGH events); v2 built, not adopted; no dividends, demergers or rights in any ledger; FMP does not expose demergers or rights | DECISION / EXT | `E12-S3-ledger-v2.md`; `docs/fmp/06` §3 | operator, architect | Total-return series and adjustment need a sourced NSE corporate-action feed |
| G24 | Adjustment is omission-based in research and absent in the engine's momentum factor; no `adj_factor` stored | DECISION | `corporate-action-flagging-2026.md`; D8 in `docs/fmp/01` | architect | Whether the platform serves adjusted series or factors |

## 4. Fundamentals and point-in-time

| # | Gap | Kind | Evidence | Owner | Why it matters |
|---|---|---|---|---|---|
| G25 | US statements carry restatements under original filing dates (2.5% pooled; revenue 5.8%); builds not backtest-eligible; three remedies listed, none chosen | DECISION | ADR-055 addendum 2; `E11-S1-sec-restatement-results.md` | operator, architect | PIT fundamentals for both platforms |
| G26 | Indian statements have no publication dates; ANNOUNCED upgrade depends on NSE announcement history that is partial (307 docs, 22 symbols) | DEBT / IMPL | `docs/fmp/05` §5; `announcement_dates.py`; `data-refresh-preflight.md` §5 | architect | A market-wide results-announcement history source |
| G27 | FMP history revision frequency unknown until the re-pull due about 2027-01-20 | EXT | `docs/fmp/11` §5; E05-S2 | operator | How much weight revision capture can carry |
| G28 | FMP fiscal-year and period labels for April–March companies unverified | EXT | runbook §10 (`income_statement_bulk` as a trial first) | operator | Quarterly bulk capture correctness |
| G29 | `qe.data.fundamentals` and `qe.data.universe` are built and parity-tested but wired into nothing; the `qe.ai` fundamentals tool is decided (O4) but not built; whether `qe.ai` may read RESEARCH_ONLY Indian builds is open | IMPL / DECISION | E16-S1, E16-S2 memo §7 | operator | First real consumer of platform fundamentals |
| G30 | Two knowledge-time vocabularies exist: `available_at` + quality tiers (lake) and `knowledge_ts` + `knowledge_basis` (corpus, RSX proposal); AEI's PIT is design-only | DECISION | `pit.py`; `qe/ai/corpus`; ecosystem report §4.4 | architect, AEI | One canonical contract |
| G31 | `accepted_at` timezone from FMP unknown; US time-of-day availability not used | EXT | E15-S1 §2 | architect | Sub-day PIT precision |

## 5. Providers and licensing

| # | Gap | Kind | Evidence | Owner | Why it matters |
|---|---|---|---|---|---|
| G32 | FMP licence terms not read by the operator; scope is personal research only (ADR-053 open, E04-S1) | EXT / DECISION | `docs/fmp/13` ADR-053; `docs/fmp/14` | operator | A platform serving two applications must know what redistribution, if any, is permitted |
| G33 | FMP bandwidth accounting (wire vs decoded bytes), the real rate limit, and bulk-endpoint limits are unverified; no usage headers | EXT | `docs/fmp/05` §6, §10; runbook §6 | operator | Shared-key metering for two consumers |
| G34 | FMP WebSocket never tested; Indian data stated 15-minute delayed | EXT | `docs/fmp/04` §G; E05-S3 deferred | architect | Only if streaming is in scope |
| G35 | FMP US daily prices failed all gates (duplicates, DST-era date shifts, ticker reuse, delisting dates, rounding, missing pre-2020 leavers); the Yahoo/Nasdaq lake remains the US source and is unofficial, LOW-trust-promoted | DECISION | `E10-S1-us-price-gate.md` | architect, AEI | US price source for the platform; AEI holds a licensed Alpha Vantage subscription never run live |
| G36 | Provider precedence between FMP and Alpha Vantage for US reference, fundamentals and prices is undefined | DECISION | this discovery; ecosystem report §2.1 | architect, AEI | Single acquisition, multiple consumers |
| G37 | Zerodha historical and WebSocket access require a daily interactive login; automation is not endorsed by the broker | EXT / DECISION | ecosystem report §5.3; `data-refresh-preflight.md` §4 | operator | Platform cannot schedule Zerodha pulls unattended |
| G38 | Yahoo and Nasdaq endpoints are unofficial; reproducibility of a re-download is not guaranteed (adj_close rescales with each dividend) | DEBT | `E03-S1-us-restore.md` §3 fresh fetch comparison | architect | Raw retention is the only defence |
| G39 | NSE downloader cannot distinguish a holiday 404 from a transient failure; no holiday list at download time | DEBT | `data-refresh-preflight.md` §2, §9 | architect | Ingestion completeness checks against a calendar |
| G40 | NSE results-calendar script produces no output (API 404s) | DEBT | `docs/fmp/02` "not present"; ecosystem report §2.3 | architect | Alternative source for Indian results dates |
| G41 | BSE-only price depth in general, India 5-minute start date, and the `delisted-companies` quality (future dates, 1970-01-01, repeats) are only sampled | EXT | `docs/fmp/05` §10.3 | architect | If BSE coverage is in platform scope |

## 6. Identity and universes

| # | Gap | Kind | Evidence | Owner | Why it matters |
|---|---|---|---|---|---|
| G42 | NSE symbol history (renames, delistings) has no source; 727 lake symbols stopped trading 2016–2025; FMP lists 296 and no Indian rename before 2026-02 | EXT / IMPL | E05-S1 §10.2; E08-S1 | architect | A historical NSE symbol-change feed (NSE's own file was named) |
| G43 | NIFTY index membership history is unavailable from FMP; none exists in the lake; v1's universe YAML lists are current only | IMPL / EXT | `docs/fmp/06` §3; `configs/universe_modes.yaml` | architect | Survivorship-free Indian universes |
| G44 | US pre-2020 survivorship cannot be fixed from FMP's delisted list or the failed price backfill; S&P 500 spells with unknown starts force every reader to choose | DEBT | E10-S1 I3; E15-S3 | architect | Honest US universes before 2020 |
| G45 | Sector and industry are current-only snapshots (`classification_asof`); no historical classification source | EXT | `docs/fmp/08` §2; `docs/fmp/11` §7 | architect | Sector-neutral research |

## 7. Platform architecture decisions not yet made

| # | Gap | Kind | Evidence | Owner |
|---|---|---|---|---|
| G46 | Table format: plain Parquet + manifests (today) vs Iceberg (north star) for a two-consumer platform | DECISION | ADR-037 item 5; NS-1 §2.4; `docs/fmp/07` §6 | architect |
| G47 | Metadata and provenance store: files (QE) vs SQLite (AEI) vs PostgreSQL (brief) | DECISION | ADR-047 revisit triggers (second writer, second machine, UI) | architect |
| G48 | Access pattern for AEI: SQL, API, or files; QuantEmbrace needs files only and cannot take a runtime network dependency in `qe` | DECISION | AI import boundary; `qe/data` readers | architect, AEI |
| G49 | How snapshot ids (`ds-…`) survive migration: preserve the format, wrap it, or re-pin every consumer config (a governance event per book) | DECISION | `qe/data/snapshot.py`; ADR-042 | architect, operator |
| G50 | Whether the platform owns the human approval registry and its per-ingest semantics, and how `backtest_eligible` is expressed for AEI | DECISION | `fmp-datasets.toml`; ADR-046 | architect |
| G51 | Which prior exchange design (RSX v1 files from AEI into QE quarantine) is superseded, and which of its rules (`knowledge_ts` at close, 75/90-day lags) are kept | DECISION | ecosystem report §4 | architect, AEI |
| G52 | A shared feature layer: QuantEmbrace has none (factor scores in strategy code, close-only AI indicators, v1 FeatureSet frozen); QE-OPT-002 asks for one PIT feature function | DECISION | `remaining-tasks.md` | architect |
| G53 | Streaming scope: nothing in QuantEmbrace needs real-time data today; if it returns, the v1 contracts and a one-way tee to raw are the designs | FUTURE | NS-1 §4.3 | architect |
| G54 | Derivatives scope (NSE F&O chains exist; tracks closed) | FUTURE | consolidation memo | architect |
| G55 | Operator capacity: the roadmap's working agreement is "one story at a time, every wave stops for approval"; the platform build will compete with the stalled cadence and the Dec-2026 forward gate | DECISION | `docs/fmp/14` working agreement; `forward-factor-validation-gate.md` | operator |

## 8. Questions that need the AEI handoff to answer

1. AEI's canonical identifiers, timestamps, currency handling and provenance columns, to merge with §B and §C of the contract catalog.
2. AEI's Alpha Vantage datasets, quotas, licence terms and whether live packs have run since the 2026-12-06 report.
3. AEI's required access pattern (SQL over SQLite today) and whether it can read Parquet or needs a service.
4. AEI's Airflow setup and whether it is the intended platform scheduler.
5. AEI's point-in-time design (its ADR-035 d5) and how its supersede-not-edit history maps to revisions-as-rows.
6. AEI's hard boundaries (no brokerage, no Indian exchanges) and how a shared platform keeps them intact while serving NSE data to QuantEmbrace.
7. Which US price source AEI treats as primary, to settle G35 and G36.

---

## What this list does not contain

Assumptions. Where a fact could not be checked (AWS state, FMP dashboard, Parquet row counts beyond the 2026-12-22 scan, the intraday symbol count), it is listed as a gap above rather than filled in.
