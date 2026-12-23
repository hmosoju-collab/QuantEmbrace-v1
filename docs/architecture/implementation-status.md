# QuantEmbrace × TradingAgents Hybrid — Implementation Status Audit

> Audit date: 2026-10-01 · Branch `feature/hybrid-ai-research` @ `7b16627` (61 commits ahead of `main`, no upstream; nothing pushed).
> Method: code read + import/grep analysis + an offline run of `tests/qe` (fake LLM backend, no network, no spend). Documentation was treated as a claim to verify, not as evidence.
> This document is descriptive. Nothing was changed to produce it. Task register: [remaining-tasks.md](remaining-tasks.md).

## Status vocabulary

| Status | Meaning | Score used in §9 |
|---|---|---|
| IMPLEMENTED | Code exists, is wired to an entry point, and is exercised by tests | 1.0 |
| PARTIALLY_IMPLEMENTED | Works with a material gap (one source only, unused, scaffold) | 0.5 |
| DIFFERENT_FROM_TARGET | A working component exists but takes a different shape from the target diagram | 0.5 |
| BLOCKED | Code complete but cannot run for an external reason | 0.0 |
| NOT_IMPLEMENTED | No functioning code (a stub or spec does not count) | 0.0 |
| UNKNOWN | Could not be verified (excluded from the score) | — |

## 1. Two stacks, one target

The repository contains two trading stacks. The audit has to keep them apart:

| Stack | Path | Status per CLAUDE.md / ADR-037/038 | Role in this audit |
|---|---|---|---|
| **v1** Kafka intraday micro-services | `services/` | **Frozen fallback**; intraday strategies retired (ADR-033/034) | Source of the HMM/GBT scaffolds, the `UNIVERSE_MODE` modes, and the old v1 LLM `StrategySelector` |
| **v2** deterministic engine `qe` | `qe/` (excluding `qe/ai`) | The live research and paper path | Quant engine, backtest, risk, execution, live gate |
| **Hybrid AI layer** `qe.ai` | `qe/ai/` | ADR-043, offline and advisory | AI agents, debate, ResearchSignal, fusion |

## 2. Master status matrix

### 2.1 Headline rows (format requested)

| Component | Target | Actual | Status | Evidence | Remaining Work |
|---|---|---|---|---|---|
| Market Data | Yes | Historical EOD lake (NSE bhavcopy 2016→, US 2005→, F&O/options), content-hashed snapshots. `qe paper` reads the freshest EOD lake data. The real-time tick feed exists only in frozen v1 | PARTIALLY_IMPLEMENTED | `qe/data/{lake,panel,snapshot,feed}.py`; `scripts/backtest/download_*`; `services/data_ingestion/` (v1) | Real-time is not needed for monthly books; no action until an intraday strategy exists |
| HMM | Yes | **No functioning HMM.** v1 `RegimeClassifier` is an hmmlearn shell that loads a `DummyClassifier` stub (returns `"unknown"`, confidence 0.0), and `hmmlearn` is not in any requirements file. qe/qe.ai use a deterministic PIT SMA-200 proxy instead | DIFFERENT_FROM_TARGET | `services/ai_engine/classifiers/regime_classifier.py:20`; `services/ai_engine/models/model_registry.py:16,63`; `qe/research/regime.py`; `qe/ai/tools/regime.py` | Decide (ADR) whether an HMM is still wanted; if yes, train it PIT and compare it with the SMA proxy in a pre-registered study |
| GBT | Yes | **No trained model.** v1 `SignalQualityScorer` loads a `DummyClassifier`, so the quality score is a constant 0.5. `lightgbm` is not in requirements. qe has no quality scorer | NOT_IMPLEMENTED | `services/ai_engine/scorers/signal_quality_scorer.py:10,24` | Phase-9 leakage-free dataset, then training and a forward test. Low priority: the intraday strategies it scored are retired |
| AI Research | Yes | `qe.ai`: 10 agents, debate, critic, synthesizer, DAG orchestration, journal, CLI (`python -m qe.ai research\|report\|fuse\|…`). Validated only on the FakeLLM backend | IMPLEMENTED (code) / real model BLOCKED | `qe/ai/orchestration/graph.py`; `qe/ai/cli.py`; 591+ AI tests | Make the first real-model run (P10). Bedrock 403/404s on this AWS account; the first-party backend needs `ANTHROPIC_API_KEY` |
| Technical Agent | Yes | LLM analyst over code-computed PIT evidence (momentum, volatility, SMA distance) | IMPLEMENTED | `qe/ai/agents/technical.py`; `qe/ai/tools/market_data.py` | Real-model validation |
| Risk Agent | Yes | LLM analyst over code-computed risk metrics. **Advisory only.** The authoritative veto is the deterministic `hard_flags` in fusion | IMPLEMENTED | `qe/ai/agents/risk.py`; `qe/ai/tools/risk.py`; `qe/ai/fusion/quant.py:hard_flags` | — |
| Research Fusion | Yes | Deterministic fusion with 4 modes. Default `AI_ADVISORY`: AI weight 0, so the decision equals the engine's pick (parity proven). The output is a **report only** and never reaches `qe.engine` / `qe.risk` | IMPLEMENTED (offline) | `qe/ai/fusion/engine.py`; `qe/ai/fusion/config.py` (weight ceilings in code); `tests/qe/ai/test_ai_fusion_parity.py` | The link fusion → quant validation → risk engine is deliberately absent (see §4) |
| Risk Engine | Yes | `qe.risk`: 6 ordered fail-closed checks (long-only, weight cap, gross ≤1, cash ≥0, max positions, max turnover) plus the kill switch with drawdown and staleness triggers | IMPLEMENTED | `qe/risk.py:evaluate`; `qe/killswitch.py`; `qe/engine/paper.py:33` | No sector cap or daily-loss check in qe (v1 has both; they are appropriate only for intraday) |
| Execution | Yes | `reconcile` → `SimBroker` / `PaperBroker` (same fill code); paper==sim parity proven to ₹0.00 | IMPLEMENTED | `qe/execution.py`; `tests/qe/test_paper_engine.py`, `test_parity_delivery_book.py` | ⚠ **Operational:** no `qe paper` session has run since 2026-07-15. Both paper books show `last_rebalance: null` (see §7) |
| Broker Isolation | Yes | `PaperBroker` is a distinct simulate-only type. `LiveBroker` needs **both** a valid `LiveGateToken` (minted only by the evidence ceremony, which refuses today) **and** an explicit client. No real adapter is wired into qe | IMPLEMENTED | `qe/execution.py:116-154`; `qe/live_gate.py`; `tests/qe/test_broker_isolation.py`, `test_live_gate.py` | — |
| Post Trade AI | Yes | Deterministic trade reviews plus an LLM lesson. Lessons are stamped with knowledge time and feed hypotheses via `lessons_known_at(cutoff)` | IMPLEMENTED (fake-validated) | `qe/ai/post_trade/{pipeline,review,trades}.py`; `qe/ai/agents/post_trade.py`; `tests/qe/ai/test_ai_post_trade.py` | Real-model lessons. The input trades are limited because the paper books have never rebalanced |

### 2.2 Data layer

| Component | Status | Evidence | Note |
|---|---|---|---|
| Market data ingestion | IMPLEMENTED | `scripts/backtest/download_*` (bhavcopy, F&O, NSE announcements); `qe/data/lake.py` | v1 Kite WebSocket ingestion is frozen |
| Historical data | IMPLEMENTED | `backtest-data/lake/{ohlcv,futures,options}` | NSE 2016→, US 2005→ |
| Real-time data | DIFFERENT_FROM_TARGET | `qe/data/feed.py`: "live" means the freshest EOD lake data | Correct for monthly positional books |
| Data normalization | IMPLEMENTED | `qe/data/panel.py`, `lake.py` | |
| Feature engineering | PARTIALLY_IMPLEMENTED | Factor scores in `qe/strategy/factor_book.py`; AI evidence in `qe/ai/tools/*`; v1 `ai_engine/features/feature_pipeline.py` | No shared, versioned feature store; features are computed separately in each module |
| Timestamp handling | IMPLEMENTED | `qe/clock.py` (`market_tz`, `market_close_time`); tz-aware validators in `Evidence`, `ResearchSignal`, `Document` | Two IST-hardcoding bugs were fixed in the US work (P3/P5) |
| Data quality validation | PARTIALLY_IMPLEMENTED | Snapshot SHA-256 re-verification (`qe/data/snapshot.py`); corpus quarantine (`qe/ai/corpus/ingest.py`); stale-data hard flag | No standing OHLC sanity or gap checker in `qe` (it exists as a skill and lab design only) |
| Data versioning | IMPLEMENTED | `qe/data/snapshot.py` content-hashed `snapshot_id`; pinned in every research report | |

### 2.3 Quant engine

| Component | Status | Evidence | Note |
|---|---|---|---|
| HMM regime detection | DIFFERENT_FROM_TARGET | See §2.1 | Stub in v1; SMA proxy in qe |
| GBT quality scorer | NOT_IMPLEMENTED | See §2.1 | Stub constant 0.5 |
| Technical indicators | IMPLEMENTED | `qe/ai/tools/market_data.py`; factor computations | |
| Strategy engine | IMPLEMENTED | `qe/strategy/{base,factor_book,risk_parity}.py`; `qe/engine/{core,sim,paper}.py` | |
| Strategy registry | IMPLEMENTED | `qe/research/registry.py`; `governance/experiment-registry.jsonl` (2 entries) | |
| Signal generation | IMPLEMENTED | Factor-book target weights → `qe/risk.py:Proposal` | |
| Strategy lifecycle | PARTIALLY_IMPLEMENTED | `qe/research/lifecycle.py` (7 states, human approver required, AI identities refused); `python -m qe lifecycle` | **The ledger `governance/strategy-lifecycle.jsonl` does not exist**, so no strategy has ever been enrolled. The engine does not check lifecycle state before running a book |
| Strategy GRAVEYARD | PARTIALLY_IMPLEMENTED | `GRAVEYARD` state in `lifecycle.py`; `governance/research-eliminated-families.yaml` is used by the hypothesis pipeline | The eliminated families live in YAML and the consolidation memo, not in the lifecycle ledger |

### 2.4 Backtesting

| Component | Status | Evidence | Note |
|---|---|---|---|
| Backtesting engine | IMPLEMENTED | `qe/research/study.py`, `us_study.py`; `qe/engine/sim.py` | The AWS lab (`services/strategy_engine/backtesting`) is `[PLANNED]` per CLAUDE.md |
| Walk-forward | IMPLEMENTED | `qe/research/walkforward.py`; `tests/qe/test_walkforward_study.py` | |
| Out-of-sample | IMPLEMENTED | Walk-forward IS/OOS; `journals/rplite-historical-oos-*` | |
| Transaction costs | IMPLEMENTED | `qe/costs.py` (full NSE stack plus US) | |
| Slippage | IMPLEMENTED | `qe/costs.py:30` (5 bps per leg, fixed) | Fixed-bps model; no volume- or spread-dependent slippage |
| Latency assumptions | PARTIALLY_IMPLEMENTED | Fills at the as-of close (`SimBroker`) | No explicit latency model; acceptable for monthly EOD books |
| Look-ahead protection | IMPLEMENTED | `Context.at` PIT slice; `qe/research/regime.py` (F-10 fix) | `wf_v1.regime_series` still leaks, but is retained only as a parity anchor |
| Survivorship-bias controls | PARTIALLY_IMPLEMENTED | NSE lake is built from daily bhavcopy, so delisted names that traded are present; `scripts/backtest/qc_cloud/xsmom_survivorship_test.py` | The US lake is a current-membership list (survivorship flagged in the US pivot) |
| Reproducible experiments | IMPLEMENTED | Frozen config hash + `code_sha` + `snapshot_id` + journal on every run | |

### 2.5 Risk

| Component | Status | Evidence | Note |
|---|---|---|---|
| Risk engine | IMPLEMENTED | `qe/risk.py` (a crashing check counts as a rejection) | |
| Position sizing | IMPLEMENTED | Factor weights / risk parity → `target_qty` | |
| Maximum position size | IMPLEMENTED | `check_weight_cap` | |
| Maximum daily loss | DIFFERENT_FROM_TARGET | Not in qe; v1 `risk_engine/validators/loss_validator.py` (frozen) | For monthly books the drawdown kill-switch trigger stands in for it |
| Maximum drawdown | IMPLEMENTED | `qe/killswitch.py` `drawdown_trigger`, wired in `qe/engine/paper.py` | |
| Exposure limits | PARTIALLY_IMPLEMENTED | `check_gross_exposure`, `check_long_only` | No sector or industry cap in qe (v1 `sector_validator.py`) |
| Kill switch | IMPLEMENTED | `qe/killswitch.py` (idempotent, one state file); `python -m qe kill` | |
| Strategy eligibility | PARTIALLY_IMPLEMENTED | Forward Factor Gate (`check_forward_gate.py`); lifecycle states | Not enforced at engine start |
| Paper/live gate | IMPLEMENTED | `qe/live_gate.py` token ceremony (refuses today); `governance/live-gate/` | |

### 2.6 Execution

| Component | Status | Evidence | Note |
|---|---|---|---|
| Execution engine | IMPLEMENTED | `qe/execution.py:reconcile`, `qe/engine/*` | |
| Broker abstraction | PARTIALLY_IMPLEMENTED | `SimBroker` / `PaperBroker` / `LiveBroker` port | No real broker adapter is wired into `LiveBroker` (deliberate, M6+) |
| Paper broker | IMPLEMENTED | `qe/execution.py:PaperBroker` | |
| Live broker isolation | IMPLEMENTED | Double gate; `tests/qe/test_broker_isolation.py` | |
| Order validation | PARTIALLY_IMPLEMENTED | `qe.risk` checks; unpriced symbols are skipped in `reconcile` | v1 `UniverseOrderValidator` (the final hard gate) has no qe equivalent; the universe is `qe/universe.py:liquid_universe` |
| Execution logging | IMPLEMENTED | `qe/journal.py`: every verdict and fill is journaled | |
| Broker credential isolation | IMPLEMENTED | `qe` holds no broker credentials; `LiveBroker` requires an explicitly passed client | v1 Zerodha tokens are in DynamoDB / Secrets Manager (frozen stack) |

### 2.7 AI / TradingAgents layer — per-agent detail

All agents share one runner, `qe/ai/agents/base.py:run_agent`. **Agents have no tools.** Code runs the PIT tools, and the agent receives only evidence *values and meanings* (no dates or run ids, ticker masked by default) inside untrusted-data blocks. Its output is strict JSON, schema-validated, and may cite only allow-listed evidence ids. Model: `ModelProfile` from config (`claude-opus-5-5` for both tiers in `configs/qe_ai_research_anthropic.yaml`; `FakeLLM` in tests). Every agent is invoked from `qe/ai/orchestration/graph.py`, so each one is wired to `python -m qe.ai research`.

| Agent | Source | Purpose | Inputs (evidence source) | Output schema | Status | Used? |
|---|---|---|---|---|---|---|
| Technical | `agents/technical.py` | Directional technical view | `tools/market_data.py` (PIT panel) | `analyst/1` → `technical_score` | IMPLEMENTED | Yes (FAST/STANDARD/DEEP) |
| Fundamental | `agents/fundamental.py` | Fundamental view | `tools/unavailable.py:fundamentals` (always UNAVAILABLE) | `analyst/1` | NOT_IMPLEMENTED (no data source) | Called, but 0 LLM calls |
| News | `agents/news.py` | News impact | `tools/documents.py` → curated NSE announcements corpus (headline + category only, ≤5, 30-day window, `knowledge_ts ≤ cutoff`) | `analyst/1` → `news_score` | PARTIALLY_IMPLEMENTED (one source, headlines only, no macro news) | Yes (STANDARD/DEEP). ⚠ The docstring still says "No news source exists" (stale) |
| Sentiment | `agents/sentiment.py` | Sentiment | `tools/unavailable.py:sentiment` (always UNAVAILABLE) | `analyst/1` | NOT_IMPLEMENTED (no data source) | Called, but 0 LLM calls |
| Regime | `agents/regime.py` | Market regime commentary | `tools/regime.py` (PIT SMA-200 proxy, INDIAVIX) | `analyst/1`; label from tool | IMPLEMENTED | Yes (once per run) |
| Risk | `agents/risk.py` | Risk narrative | `tools/risk.py` (vol, drawdown, data age) | `risk/1` → `risk_score` | IMPLEMENTED (advisory; not the veto) | Yes |
| Bull | `agents/bull.py` | Bull argument | Analyst observations + evidence | `debate/1` | IMPLEMENTED | STANDARD (1 round), DEEP (2) |
| Bear | `agents/bear.py` | Bear argument | Same | `debate/1` | IMPLEMENTED | STANDARD/DEEP |
| Critic | `agents/critic.py` | Contradictions, unsupported claims | Analysts + debate | `critic/1` | IMPLEMENTED | STANDARD/DEEP |
| Synthesizer | `agents/synthesizer.py` | Consensus and confidence | All of the above | `synthesis/1` → `ai_confidence` | IMPLEMENTED (deterministic in FAST) | Yes |
| Hypothesis | `agents/hypothesis.py` | Draft strategy hypotheses | Research journal + `lessons_known_at` | `hypotheses/1` | IMPLEMENTED (drafts only) | `qe.ai hypothesize` |
| Post-trade | `agents/post_trade.py` | One lesson per trade review | Deterministic trade review | `post_trade/1` | IMPLEMENTED | `qe.ai post-trade` |

| Structure | Status | Evidence |
|---|---|---|
| AI research subsystem | IMPLEMENTED | `qe/ai/` (6.3k LOC), own entry point `python -m qe.ai` |
| Agent abstraction | IMPLEMENTED | `AgentSpec` + `run_agent` (`agents/base.py`) |
| Debate engine | IMPLEMENTED | `orchestration/debate.py` |
| Research state | IMPLEMENTED | `orchestration/state.py` |
| Research orchestration | IMPLEMENTED | `orchestration/graph.py` (explicit DAG, modes FAST/STANDARD/DEEP) |
| Structured ResearchSignal | IMPLEMENTED | `models/signal.py`: versioned `research_signal/1`, frozen; **`ai_score`, `contamination_risk` and PIT validity are recomputed and must match**; contains no order, quantity or side fields |
| ResearchReport | IMPLEMENTED | `models/report.py` (config_hash, data_snapshot_id, code_sha, tokens, failures) |
| AgentObservation | IMPLEMENTED | `models/observation.py` (non-OK status may not carry scores) |
| Real LLM backend | **BLOCKED** | `llm/bedrock.py`, `llm/anthropic_api.py`, `qe/ai/probe.py` are built; Bedrock 403/404 on the account; no first-party key on this machine; **$0 spent; no real call ever made** |

## 3. AI tool security

The LLM has **no tool-calling at all.** No `tools` parameter is sent and there is no tool-use loop. `grep "tool_use|tools="` over `qe/ai` returns nothing. Python code calls the tools and hands the model evidence values. The table below separates the model from the `qe.ai` process.

| Capability | LLM (model) | `qe.ai` process (code) | Control / evidence |
|---|---|---|---|
| Filesystem read | DENIED | ALLOWED: lake (via `ResearchDataAPI`), engine journals, own corpus | `tools/pit.py`: tools never see a path |
| Filesystem write | DENIED | ALLOWED only under `journals/ai`, `reports/qe-ai`, `backtest-data/ai_cache`, `backtest-data/ai_corpus`; `paper-*` names refused; symlink escape refused | `qe/ai/paths.py:safe_write_path` (used by every writer, 15 call sites) |
| Shell | DENIED | DENIED: no `subprocess` / `os.system` / `eval` / `exec` in `qe/ai` | grep (no hits) |
| AWS (boto3) | DENIED | DENIED: boto3 is banned in `qe.ai` (import allowlist test); Bedrock is reached only via the `anthropic[bedrock]` SDK in `llm/bedrock.py` | `tests/qe/ai/test_ai_boundary.py` |
| S3 / DynamoDB | DENIED | DENIED | Import allowlist (no boto3, no `services.*`) |
| Broker | DENIED | DENIED: `qe.ai` cannot import `qe.engine`, `qe.execution`, `qe.risk`, `qe.cli` or `qe.research` | AST + fresh-interpreter boundary tests |
| Credentials | DENIED | The SDK resolves `ANTHROPIC_API_KEY` / the AWS chain itself; `qe.ai` never reads it. Prompts are secret-scanned before sending (the call is refused if one is found); journal and errors are redacted | `llm/gateway.py:_call`; `guardrails.py` |
| Network | DENIED | ALLOWED only to the configured LLM endpoint, and only with `--allow-llm-spend` | `llm/__init__.py:build_client` (`SpendNotAllowed`) |
| External APIs (news etc.) | DENIED | NSE announcements are fetched by a **separate script** (`scripts/backtest/download_nse_announcements.py`), not by `qe.ai`; `qe.ai` only curates the raw files (sanitize → screen → quarantine) | `qe/ai/corpus/ingest.py` |

Verdict: the target shape is met (**AI → controlled research tools → approved data**). Nothing in the code gives the model arbitrary system access. Residual risks: the write guard is in-process Python, not an OS sandbox; the AWS credentials the Bedrock SDK picks up are the operator's default chain (no least-privilege IAM role yet, `[PLANNED]` in security-model T10).

## 4. AI → Quant integration (exact code path)

```
qe.ai research  ─► ResearchSignal (journals/ai/<run>.jsonl)      IMPLEMENTED
qe.ai report    ─► reports/qe-ai/<run>/signals.jsonl              IMPLEMENTED
qe.ai fuse      ─► fusion.engine.fuse(quant_rows, signals, cfg)    IMPLEMENTED (offline)
                     quant side = qe.ai.tools.quant_view (recomputes the book factor, read-only)
                     hard flags = deterministic veto (stale / no price / outside universe / vol / DD)
                ─► reports/qe-ai/<run>/fusion-*.md|jsonl           ← PATH ENDS HERE
Quant validation of the fused decision                            NOT IMPLEMENTED
qe.risk.evaluate on an AI-influenced proposal                     NOT IMPLEMENTED
qe.engine / PaperBroker consuming any qe.ai output                NOT IMPLEMENTED (forbidden by tests)
```

There are **no importers of `qe.ai` outside `qe/ai` and `tests/qe/ai`** (grep across the repo). This is a deliberate ADR-043 decision (RA-1 F-4: "AI cut from the hot path"), not an omission. The target diagram's `RESEARCH FUSION → QUANT VALIDATION → RISK ENGINE` link is therefore **DIFFERENT_FROM_TARGET by design**. Its replacement, the forward AI shadow gate (`qe/ai/shadow/`, `configs/qe_ai_shadow_gate.yaml`), is an unsigned **DRAFT**.

## 5. AI → broker assessment: **SAFE**

- **`qe.ai` (LLM):** no import edge to `qe.engine`, `qe.execution`, `qe.risk`, `qe.cli`, `qe.research`, `services.*` or boto3, and no `place_order` / `submit_order` / `Broker` symbol anywhere in `qe/ai`. The guardrails also block order and live-trading language in model output (`guardrails.py:_FORBIDDEN_PATTERNS`, giving status BLOCKED). Even if every guard failed, the model returns JSON that becomes report rows; no consumer exists. `LiveBroker` is independently unconstructible without a gate token and an explicit client.
- **v1 LLM `StrategySelector`** (`services/ai_engine/agents/strategy_selector.py`, Claude Haiku): it reads `strategy-config`, fills, risk-state and regime-log, and its **only write** is `put_item` to `strategy-recommendations` (line 299). No code reads that table to act on it; the operator acts manually. No path to the broker. The stack is frozen.
- **v1 ML enrichment** (`ai_engine/enrichment/signal_enricher.py`) sits *in* the v1 signal path but only appends `regime`, `quality_score` and `filtered` to an existing signal. It cannot create a signal, side or quantity, and its models are stubs. It is not an LLM. Informational only.

## 6. Look-ahead bias: **PARTIALLY_PROTECTED**

**Protected (enforced in code, with tests):**
- Market data: `ResearchDataAPI.at` picks the last row knowable at `as_of` (a same-day bar is invisible before the close). All tools read through `Context.at`.
- Evidence timestamps: every `Evidence.knowledge_ts` is tz-aware. `ResearchSignal` raises `LookaheadViolation` if any attached evidence is after `information_cutoff`.
- News: `Document.knowledge_ts` is the *later* of the dissemination and announcement times (a date-only item is treated as 23:59:59 IST); `documents_for` filters `knowledge_ts ≤ cutoff`; future-dated records are rejected at ingest.
- Fusion ignores any signal whose `information_cutoff` differs from the decision cutoff.
- Index series are never forward-filled; a stale value counts as UNAVAILABLE.
- Research and model cutoffs are recorded on each signal.

**Not fully protected:**
1. **Model pretraining memory** cannot be prevented, only flagged. `contamination_risk` (decision date ≤ knowledge cutoff + 90 days) forces fusion weight 0, and the rule "historical AI backtests are not evidence" is policy. For the configured model (cutoff 2026-06-30) the first clean decision date is **2026-09-30**.
2. **Backfilled corpus text:** historical announcements are fetched from today's NSE API, so headline wording reflects the record as of fetch, not as originally published. Amendments after publication are not versioned.
3. **Historical fundamentals:** no source exists, so there is nothing to leak today, but there is also no PIT filing-date design yet.

## 7. Configuration modes

| Item | Finding |
|---|---|
| `PAPER_SAFE_START` / `PAPER_EXPAND` / `LIVE_ADVANCED` | Exist **only in v1**: `services/shared/universe/modes.py`; `execution_engine/service.py:441` reads `UNIVERSE_MODE` (default `PAPER_SAFE_START`); `fail_if_no_snapshot=mode.is_live`; promotion via `scripts/evaluate_promotion_gate.py` (report-only) |
| qe equivalent | No universe-mode concept (`qe/universe.py:liquid_universe` top-N by trailing turnover). Live is controlled by the type system and token ceremony, not an env var |
| Can LIVE be enabled accidentally? | **qe: no.** It needs a minted `LiveGateToken` (12 forward months, ≥3 clean paper sessions, a signed human approval file, kill-switch state, lake freshness) plus a hand-supplied client. **v1:** needs `QE_EXECUTION_LIVE_TRADING_ENABLED` (commented out in userdata) plus `paper_trade=False` (must be a JSON boolean, F-1) plus a LIVE snapshot; frozen |
| AI fusion modes | `AI_DISABLED` / `AI_ADVISORY` (default, weight 0) / `AI_WEIGHTED` (≤0.20) / `AI_EXPERIMENTAL` (≤0.50). Ceilings are enforced in code, and non-zero weights only in the `study` context |
| ⚠ Operational finding | `backtest-data/paper_book/qe_{delivery,momentum}-book-paper_state.json`: `last_rebalance: null`, cash ₹10,00,000, last modified 2026-07-15. **No `qe paper` journal after 2026-07-15**, so the Jul-31, Aug-31 and Sep-30 rebalances were not run. The decommission gate is stuck at 2/≥3 and forward accrual of the paper books is stalled |

## 8. Tests

Run: `python3.11 -m pytest tests/qe -q` (pyenv 3.11.8, offline, FakeLLM), excluding the iCloud duplicate files `* 2.py`.

| Suite | Result |
|---|---|
| `tests/qe` (engine + qe.ai) | **782 passed, 1 failed, 1 collection error**, 0 skipped |
| ↳ failure | `test_ai_boundary.py::test_qe_ai_imports_only_the_allowlist[qe/ai/llm/bedrock 2.py]`. The boundary test **correctly caught** the untracked iCloud duplicate `qe/ai/llm/bedrock 2.py` importing `anthropic` outside the two allow-listed files. It is a real local failure, but CI is unaffected because the file is untracked |
| ↳ collection error | `test_ai_fusion.py` (12 tests) needs `hypothesis`, which is not installed in the local env (CI installs it). **The fusion tests were not executed in this audit** |
| `tests/unit` (v1) | 1,988 collected, **not run**: frozen stack, about 245 known env failures, and one test makes a real boto3 HTTPS call |
| `tests/integration` / `tests/backtest` | 53 / 205 collected, not run |
| CI | `.github/workflows/ci.yml` job `test-qe` exists, but **has never run on GitHub** (branch never pushed) |

| Critical test area | Present? | Evidence |
|---|---|---|
| AI schema validation | Yes | `test_ai_schemas.py` |
| Agent behavior | Yes | `test_ai_agents.py` |
| Research orchestration | Yes | `test_ai_orchestration.py`, `test_ai_journal.py` |
| Fusion | Yes (not run locally) | `test_ai_fusion.py`, `test_ai_fusion_parity.py` |
| Risk override (hard flag beats AI) | Yes | `test_ai_fusion.py` |
| AI failure | Yes | `test_ai_llm.py` (timeout, malformed, breaker, budget, refusal) |
| Look-ahead prevention | Yes | `test_ai_tools_pit.py`, `test_ai_schemas.py`, `test_ai_corpus.py` |
| Broker isolation | Yes | `test_broker_isolation.py`, `test_ai_boundary.py`, `test_ai_engine_untouched.py` |
| Paper/live gate | Yes | `test_live_gate.py` |
| Strategy promotion | Yes | `test_strategy_lifecycle.py` (AI identities refused) |
| Security | Yes | `test_ai_guardrails.py`, `test_ai_corpus.py` (injection screen), `test_ai_dashboard.py` (escaping/CSP) |
| Reproducibility | Yes | `test_config.py`, `test_lake_snapshot.py`, parity tests |
| **Missing** | — | No test against a real model's output distribution; no end-to-end test from a real research run to a shadow-ledger entry; no test that `hypothesis` is in a local dev requirements file (`requirements-dev.txt` is empty) |

## 9. Dependencies

| Item | Finding |
|---|---|
| TradingAgents | **NOT IMPORTED.** A clean-room design adaptation (`docs/tradingagents/adaptation-analysis.md`): no code copied, no LangChain/LangGraph, no `tradingagents` package anywhere |
| New AI dependency | `anthropic[bedrock]>=1.8,<2`, optional, in `requirements-ai.txt` only; imported lazily in exactly 2 files |
| HMM/GBT libraries | `hmmlearn` and `lightgbm` are **absent** from every requirements file, although v1 docstrings depend on them; only `scikit-learn` is present (used for stub Dummy models) |
| Dev tooling gap | `requirements-dev.txt` is empty. `pytest` and `hypothesis` are installed ad hoc (CI installs them inline), and the default Homebrew Python 3.14 has neither |
| Duplicates / conflicts | None found in the requirements files. `requirements-ai 2.txt` is an iCloud duplicate |
| Security concern | None in the dependencies. The AWS credentials used by the Bedrock SDK have no least-privilege role yet |

## 10. Documentation

| Document | Status | Note |
|---|---|---|
| `docs/architecture/current-state.md` | OUTDATED | Phase-0 snapshot at `d8ca741` (2026-09-25); predates P6–P10 |
| `docs/architecture/current-trading-flow.md` | MISSING | |
| `docs/architecture/current-risk-controls.md` | MISSING | |
| `docs/architecture/data-flow.md` | OUTDATED | Says P6 is `[PLANNED]`; P6 is built |
| `docs/architecture/model-inventory.md` | MISSING | |
| `docs/architecture/strategy-inventory.md` | MISSING | The consolidation memo `docs/strategy/research-program-consolidation-2026-06-20.md` partly covers it |
| `docs/architecture/backtest-audit.md` | MISSING | |
| `docs/tradingagents/adaptation-analysis.md` | CURRENT | Clean-room statement still true |
| `docs/architecture/hybrid-ai-system.md` | CURRENT | §6 status table matches the code |
| `docs/architecture/ai-quant-boundary.md` | OUTDATED | Says "CI does not yet run tests/qe"; the `test-qe` job now exists (but has not run) |
| `docs/architecture/security-model.md` | OUTDATED | Header says P9/P10 are planned; both are built (P10 blocked) |
| `memory/open_tasks.md` | OUTDATED | Still lists 2026-04 v1 tasks; does not reflect qe or qe.ai |
| `qe/ai/agents/news.py` docstring | OUTDATED | "No news source exists"; the P9 corpus exists |
| Repo hygiene | ⚠ | **97 untracked iCloud duplicates** (`* 2.py`, `* 2.md`, `* 2.yaml`) plus 7 *tracked* ones under `.claude/` |

## 11. Completion calculation

Each row in §2.2–§2.7 plus the integration and governance rows below is scored with the vocabulary at the top of this document (UNKNOWN is excluded; none occurred).

| Group | Rows | Score | % |
|---|---|---|---|
| Data layer | 8 | 6.5 | 81% |
| Quant engine | 8 | 5.5 | 69% |
| Backtesting | 9 | 8.0 | 89% |
| Risk | 9 | 7.5 | 83% |
| Execution | 7 | 6.0 | 86% |
| AI agents + structures (18 rows: 10 analyst/debate agents excluding hypothesis and post-trade, plus 8 structures) | 18 | 15.5 | 86% |
| Integration and governance (14 rows) | 14 | 9.0 | 64% |
| **Total** | **73** | **58.0** | **≈ 79%** |

Integration and governance rows: AI Research Score 1 · Research Fusion 1 · Quant validation of AI output 0.5 · Fusion → Risk Engine 0 · Real LLM backend 0 (BLOCKED) · AI tool security 1 · Post-trade AI 1 · Strategy discovery pipeline 0.5 · Forward AI shadow gate 0.5 (DRAFT) · Observability 1 · AI failure handling 1 · AI look-ahead 0.5 · Configuration modes 0.5 · CI enforcement 0.5.

A second view, **end-to-end along the target's critical path**, scores six hops: real-model AI 0 (BLOCKED) · ResearchSignal 1 · Fusion 1 · Quant validation 0.5 · Fusion → Risk 0 · Paper execution 1. That is 3.5/6, or **≈ 58%**, and the paper hop is itself operationally stalled since 2026-07-15. The component score is high because the parts are built. The flow score is lower because the AI side has never run on a real model and is deliberately not connected to decisions.
