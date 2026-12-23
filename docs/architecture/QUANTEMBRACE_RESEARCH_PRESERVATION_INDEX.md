# QuantEmbrace — Research Preservation Index

_Discovery date: 2026-12-23 · Companion to `QUANTEMBRACE_CENTRALIZED_MARKET_DATA_PLATFORM_HANDOFF.md`._

An index of the research, design and evidence artifacts the centralized market-data platform architect should read before starting any new research. Grouped by topic; each entry gives the path, what it is, and why it is worth the architect's time. "Script-generated" marks reports a script rewrites on rerun (see `docs/backtesting/README.md`).

---

## 1. Decision log

| Path | What | Value |
|---|---|---|
| `memory/decisions.md` | ADR-001 … ADR-055 with addenda | The reasoning behind every storage, provider, identity and point-in-time choice. Read at least: ADR-005 (DynamoDB over RDS/Redis), ADR-006 (S3 for history, original bucket layouts), ADR-010/011 (Kafka-native model), ADR-019 (universe model), ADR-033/034 (intraday retired, positional pivot), ADR-037 (one deterministic engine; Iceberg deferred), ADR-038 (cutover), ADR-040 (paper due-logic and gate feeder), ADR-041 (US pivot, Yahoo/Nasdaq lake), ADR-042 (config-hash drift and rebind ceremony), ADR-043 (advisory AI, import boundary, contamination rule), ADR-044…053 (FMP), ADR-054 (`action_seq`), ADR-055 and addenda (resolver-bound curators, rehearsals, snapshot-id check, bulk pacing, restatement verdict) |
| `docs/fmp/13-architecture-decision-records.md` | ADR-044…053 in problem/evidence/decision/alternatives form | The alternatives considered (separate FMP lake, PostgreSQL + MinIO, Iceberg now, FMP as Indian price source) and why each was rejected |
| `memory/anti_patterns.md`, `memory/patterns.md` | 10 anti-patterns (Lambda polling, large data in DynamoDB, hardcoded credentials, …) and reusable patterns | Constraints the platform should respect for the trading plane |
| `CLAUDE.md` | Project rules | The governance invariants and the FMP operating rules |

## 2. Data-platform vision and lake canon

| Path | What | Value |
|---|---|---|
| `architecture/data-platform-north-star.md` (NS-1, 2026-06-15) | 20-year research-data platform vision: S3 lakehouse with Iceberg and Glue, five zones, WORM raw, ISIN key, `available_at` bitemporality, dataset/feature/model registries on one DynamoDB pattern, research-integrity layer, roadmap, risks, reconciliation with existing docs | The most complete statement of intent; §17 maps every existing component to its target role; §13 is a technology decision matrix with migration paths |
| `architecture/re-architecture-2026-07.md` (RA-1) | The `qe` engine design: one process, three clocks, two ports, journal, content-hashed config | Why the engine reads files and nothing else |
| `docs/backtesting/aws-data-lake-contract.md` | Zones, trust tiers, bucket and key layout, canonical OHLCV schema with `adj_factor`, DQ checks, loader capabilities, lifecycle, IAM | The layout the lake already follows locally |
| `docs/backtesting/no-lookahead-rules.md` | Next-bar execution, as-of corporate actions, survivorship, trailing windows, determinism | The leakage checklist the platform's PIT semantics must support |
| `docs/backtesting/daily-bhavcopy-ingestion-design.md` | Minimal official NSE daily backbone: URLs, bot-shield handling, file formats (sec_bhavdata_full, legacy, UDiFF), raw manifest, trust assignment, DQ gate, acceptance criteria | Everything about acquiring NSE daily data; UDiFF noted as the ISIN-bearing cross-check |
| `docs/backtesting/intraday-data-procurement-memo.md` | Vendor landscape (Zerodha, TrueData, GlobalDataFeeds, NSE DotEx), availability limits, licensing risks, staged path | Why deep 1-minute data is deferred and what to check before buying |
| `docs/backtesting/data-ingestion-pending-vendor-report.md` | Template for a licensed-vendor ingestion once one is chosen | Reusable intake checklist |
| `docs/backtesting/aws-backtesting-steering.md`, `aws-backtesting-specification.md`, `aws-backtest-run-registry.md`, `aws-serverless-genai-backtesting-design.md`, `aws-backtesting-implementation-plan.md`, `aws-phase0-discovery-report.md` | The AWS lab design and phase reports | Run registry and checkpoint design on DynamoDB; the Phase 0 inventory of conflicting data paths |
| `docs/backtesting/cost-slippage-model.md`, `metrics-catalog.md`, `walk-forward-validation.md`, `model-dataset-spec.md` | Lab specs | Consumer requirements a data platform need not re-derive |

## 3. FMP programme (docs/fmp/)

| Path | What | Value |
|---|---|---|
| `01-existing-architecture.md` | As-is: two systems, research-plane components, lineage, storage, provider pattern, debts D1–D9 | The prior discovery this handoff builds on |
| `02-existing-data-inventory.md` | Providers, datasets, raw and quarantine, reference, consumers, canonical schema | Sizes and coverage as of 2026-12-21 |
| `03-existing-data-quality-assessment.md` | Controls in place, defects Q1–Q11, what the FMP cross-check added | Known-defect register |
| `04-fmp-ultimate-capability-matrix.md` | Subscription terms (docs vs probe), endpoint groups A–G with US/India availability and depth | The FMP coverage map; do not re-research |
| `05a-fmp-api-verification-plan.md`, `05-fmp-api-verification-results.md` | The pre-registered probe plan and results, cross-checks, point-in-time findings, follow-ups (§10) | Primary evidence about FMP behaviour |
| `06-provider-comparison-and-gap-analysis.md` | Per-dataset role (new data, gap fill, cross validation, enrichment, replacement candidate, not available), priority ranking, gaps FMP does not close, risks | The precedence rationale |
| `07-target-data-architecture.md` | Bronze/silver/gold mapping to paths, provider precedence table, technology choices and rejections | The approved near-term design |
| `08-canonical-data-model.md` | Table designs and as-built decisions | Column semantics and the rules every new table follows |
| `09-provider-integration-design.md` | Provider contract, component rules (auth, pacing, retry, paging, checkpoint, budget, ledger), stages, failure handling, tests | The adapter specification |
| `10-fmp-ingestion-strategy.md` | Wave order, per-wave call and byte estimates, actuals, refresh policy, totals | Capacity numbers for a shared FMP key |
| `11-point-in-time-data-integrity.md` | Six kinds of time, `available_at` rules, revision capture, controls by bias, what FMP cannot provide | The PIT doctrine |
| `12-cost-and-capacity-assessment.md` | Local storage, incremental storage, processing, FMP consumption, S3 sizing, backup, capacity risks | Sizing inputs |
| `14-implementation-roadmap.md` + `backlog/fmp-backlog.csv` | Milestones M0–M8, epics, story status | What is built, approved, blocked |
| `E16-S2-qe-ai-fundamentals-tool-decision.md` | Options O1–O4 for a `qe.ai` fundamentals tool; O4 decided, O1 in force | How fundamentals will reach the AI layer |
| `E16-S3-xsmom-survivorship-preregistration.md` | Pre-registered survivorship rerun (blocked by the US price gate) | A consumer waiting on survivorship-free US prices |

### FMP evidence (`docs/fmp/evidence/`)

| Path | What |
|---|---|
| `E03-S1-lake-quality-scan.{md,json}` | Full scan of both NSE roots and the US lake; findings F1–F12; snapshot verification |
| `E03-S1-us-restore.md` | Root cause and byte-identical restore of SPY/TLT/GLD 2026; the merge fix |
| `E03-S2-calendar-investigation*.{md,json}`, `E03-S2-calendar-v2.md` | The 2019 gap, special sessions, calendar v2 (conservative) |
| `E05-S1-*` | Probe follow-ups: depth before 2006, BSE-only names, delisted and symbol-change depth, intraday depth, VIX, economic indicators |
| `E08-S1-instrument-master-coverage.md` | Own-evidence master: 3,809 rows, ISIN 62.6%, unresolved directory names |
| `E10-S1-us-price-gate.{md,json}` | FMP US prices FAIL all five gates; duplicate dates, DST-era date shifts, ticker reuse, rounding |
| `E10-S2-nse-eod-crosscheck.{md,json}` | FMP re-adjusts history for later splits; 98.04% vs 99% rule |
| `E11-S1-sec-restatement-check.md`, `-results.{md,json}`, `E11-S1-us-statements-preview.md`, `E11-S3-india-statements-preview.md`, `E11-S1-unresolved-us-symbols.txt` | Restatement verdict LOOKAHEAD_MATERIAL (2.5%); curation stats; Indian preview |
| `E12-S1-enrichment-preview.md`, `E12-S1-enriched-build.md` | FMP enrichment of the master: 18 ISIN conflicts kept as ours; 2,043 BSE cross-listings |
| `E12-S2-corporate-actions-preview.md`, `E12-S2-membership-preview.md` | `splitType` mapping, special dividends, ADR-054 text; membership spells and unknown starts |
| `E12-S3-reconciliation*.{md,json}`, `E12-S3-ledger-v2.md` | Ledger vs FMP (87.8%); why v1 missed splits (close vs opening gap); v2 design |
| `E14-S2-provider-disagreement.md` | Standing disagreement roll-up |
| `E15-S1-available-at-rules.md` | The exact PIT rules and constants |
| `E15-S3-us-universe-coverage.md` | S&P 500 coverage by year with and without unknown starts |
| `E-promotion-2026-12-22.md`, `approval-sheet-2026-12-22.md` | What was promoted, build and snapshot ids |
| `universes/{us_universe.txt, in_universe.txt, in_top500.txt, us_lake.txt}` | The symbol universes the waves were fetched for |

## 4. Calendar, corporate action and refresh engineering (docs/architecture/)

| Path | What | Value |
|---|---|---|
| `nse-trading-calendar-validation.md` | Design: why NSE's archive serves stale files for holidays; source-date and calendar controls | The root cause of holiday rows |
| `nse-calendar-implementation-2026.md` | Calendar v1 and corrected lake build report: classifications, statistics, reproducibility, remaining blockers | What v1 does and does not know |
| `corporate-action-flagging-2026.md` | Detector v1, ledger v1, omission-not-adjustment semantics in research tools | How corporate actions are handled without adjusting prices |
| `data-refresh-preflight.md` | Read-only audit of how to refresh prices, VIX and announcements; downloader behaviour table; validation checklist P1–S2; provenance assessment | The operational truth about the downloaders |
| `price-refresh-2026-09-30.md` | The refresh that extended the lake to 2026-09-30 | Archive convention `lake_archive/pre-refresh-<date>` |
| `research-information-set-preflight-2026-09-30.md`, `research-calendar-integration-2026.md` | Information-set declaration and calendar use in research | PIT declarations per run |
| `icloud-cleanup-plan.md` | Duplicate-file audit | Hygiene before any migration |
| `implementation-status.md`, `remaining-tasks.md`, `current-state.md`, `data-flow.md`, `current-state-diagram.md` | Status audits (2026-09/10) and task register (QE-OPS-001 … QE-OPT-002) | Where the platform's work overlaps open tasks (fundamentals source, feature consolidation, cadence) |
| `hybrid-ai-system.md`, `ai-quant-boundary.md`, `security-model.md` | The advisory AI layer and its enforced boundaries | What a platform client for `qe.ai` may and may not do |
| `ecosystem-integration-report-2026-12.md` | Prior AEI + QE integration research: AEI stack, gaps on both sides, RSX v1 file contract and `knowledge_ts` rules, OMS design, brokers for a resident Indian, regulation and tax, phased roadmap | The only existing cross-platform analysis; its data contract and freshness gates should be reconciled with the platform design |

## 5. Strategy research that bounds platform scope (docs/strategy, docs/backtesting reports)

| Path | What | Value for the platform |
|---|---|---|
| `docs/strategy/research-program-consolidation-2026-06-20.md` | Capstone: every tested NSE family and why it died; reusable toolkit; posture "accrue forward, deploy nothing" | Tells the architect which consumers will not exist (intraday, options, futures) |
| `governance/research-eliminated-families.yaml` | Machine-readable settled families | Same, for tooling |
| `docs/strategy/us-equities-pivot-plan.md`, `us-qc-candidate-report.md`, `us-lean-crosscheck-p2b-report.md`, `us-qe-phase3-report.md`, `us-qe-phase4-report.md`, `us-qe-phase5-report.md` | US pivot phases: lake, screen, LEAN parity, qe US support, RPLITE port, paper engine | US data requirements, timezone bugs found and fixed, the US forward gate |
| `docs/backtesting/us-eod-lake-phase1-report.md` | US lake build and validation gates | The returns-space cross-validation method |
| `docs/backtesting/zerodha-intraday-fetch-and-backtest.md`, `aws-phaseB-intraday-backtest-report.md` | Intraday fetch tooling and results | Why intraday data is not a platform priority |
| `docs/backtesting/options-vol-track-spec.md`, `options-vol-backtest-report.md`, `options-vol-sweep-report.md`, `vol-premium-study-report.md`, `overnight-futures-study-report.md`, `futures-trend-study-report.md`, `event-vol-study-report.md` | Options and futures tracks (closed) | Data sources (F&O Bhavcopy, Kite indices) and the lesson that spot proxies overstate tradable edge |
| `docs/backtesting/factor-study-report.md`, `factor-study-extended-2016-2025-report.md`, `delivery-walkforward-report.md`, `delivery-paper-book-forward-report.md`, `momentum-paper-book-forward-report.md`, `combined-book-study-report.md`, `factor-correlation-report.md`, `gap-reaction-study-report.md`, `pead-study-report.md`, `delivery-spike-report.md`, `calendar-overnight-study-report.md` | Script-generated factor and event studies | The validated loader semantics (`_load_panel`) that `qe/data/panel.py` ports |
| `docs/live-readiness/forward-factor-validation-gate.md` | Pre-registered Forward Factor Gate | The one live experiment; its data needs are monthly NSE EOD |
| `docs/research/ai-research-p0-p5-report.md`, `p6`, `p7-p10`, `lookahead-prevention.md`, `experiment-framework.md`, `strategy-discovery.md`, `tradingagents-adaptation.md`, `docs/tradingagents/adaptation-analysis.md` | Hybrid AI research reports | Contamination rule, corpus pipeline, information-set discipline |

## 6. Operations

| Path | What |
|---|---|
| `docs/runbooks/fmp-ingestion-runbook.md` | The complete FMP operating procedure, exit codes, troubleshooting, refresh plan, backup, build-all, dress rehearsals |
| `docs/runbooks/qe-operator-runbook.md` | The monthly cadence and paper session commands |
| `docs/runbooks/v1-decommission-runbook.md` | Gated teardown of the v1 stack |
| `docs/operations/observability.md`, `failure-handling.md`, `ai-configuration.md` | Journal-as-truth observability; failure matrix |
| `docs/04_services.md`, `docs/06_aws_infrastructure.md`, `docs/05_local_setup.md` | v1 service and infrastructure guides |
| `memory/` files `icloud_lake_eviction.md`, `qe_config_hash_drift_2026_07_15.md`, `us_equities_pivot_2026_07_09.md`, `fmp_provider_track.md`, `v2_rearchitecture_track.md` (auto-memory, outside the repo) | Operator lessons: eviction, hash drift, pivot history, FMP track |

## 7. Code worth reading as documentation

| Path | Why |
|---|---|
| `qe/data/snapshot.py`, `pinned_build.py` | The reproducibility contract in 320 lines |
| `services/backtesting/providers/base.py`, `ingest.py`, `validate.py`, `promote.py`, `registry.py` | The provider pipeline's docstrings state every rule |
| `services/backtesting/pit.py` | The PIT rules as executable text |
| `services/backtesting/reference_tables.py` | Table specs and row rules |
| `services/backtesting/instrument_master.py`, `instrument_us.py`, `instrument_resolver.py` | Identity rules and their limits |
| `qe/data/session_calendar.py`, `session_ingest.py` | Calendar statuses and derivation |
| `scripts/backtest/download_bhavcopy.py`, `download_us_eod.py` | The acquisition traps, in comments |
| `tests/qe/ai/test_ai_boundary.py` | The import allowlist |
| `services/backtesting/providers/fmp/catalog.toml` | Verified FMP endpoint behaviour |
