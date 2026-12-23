# QuantEmbrace Hybrid AI — Remaining Task Register

> Derived from the 2026-10-01 audit: [implementation-status.md](implementation-status.md).
> Nothing here is approved. Each task needs operator approval before work starts (CLAUDE.md). Governance invariants hold for every task: backtesting recommends and a human promotes; GenAI explains and never trades; live trading stays BLOCKED.
> Complexity: S (<½ day) · M (1–2 days) · L (multi-day) · XL (multi-week). Risk = risk to capital, governance or correctness if the task is done badly.

## P0 — Security / Blockers

### QE-OPS-001 — Resume the stalled `qe` paper cadence
- **Priority:** P0 · **Dependency:** none · **Complexity:** S (operator run) · **Risk:** High if left undone (the forward evidence clock is stopped)
- **Affected files:** none (run only); outputs `journals/paper-*`, `backtest-data/paper_book/qe_*_state.json`
- **Finding:** both qe paper books show `last_rebalance: null`, and no paper journal exists after 2026-07-15. The Jul-31, Aug-31 and Sep-30 rebalances were missed, so the decommission gate is stuck at 2/≥3 and paper-book accrual has not started.
- **Acceptance:** the operator decides whether to run the Sep-30 rebalance now. A missed month is **not** retro-filled into paper. The cadence runs in order (lake refresh → `qe study` → v1 replay → `check_forward_gate.py` → `qe paper` → `qe report`). The iCloud `dataless` check passes first (memory: icloud-lake-eviction). The ledger records why the missed months happened.

### QE-HYG-001 — Remove the iCloud duplicate files
- **Priority:** P0 · **Dependency:** operator approval to delete · **Complexity:** S · **Risk:** Medium. These files break a **security** test locally, and if one were ever committed it would ship a stale module (for example `qe/ai/llm/bedrock 2.py` imports `anthropic` outside the allowlist)
- **Affected files:** 97 untracked `* 2.*` files across `qe/`, `tests/`, `docs/`, `configs/`, `governance/`, plus `requirements-ai 2.txt`; 7 tracked `.claude/**/* 2.md`
- **Acceptance:** each duplicate is diffed against its original before deletion (all four docs checked in the audit were identical). `tests/qe/ai/test_ai_boundary.py` passes locally. A `.gitignore` rule ignores `* 2.*`. Optionally, a CI step fails on any `* [0-9].*` path.

### QE-AI-001 — Unblock a real LLM backend (P10)
- **Priority:** P0 for the AI track · **Dependency:** operator: either enable Anthropic model access on AWS (us-east-1 currently returns 403 and ap-south-1 returns 404) or export `ANTHROPIC_API_KEY` · **Complexity:** S (code done) · **Risk:** Low. The spend is gated by `--allow-llm-spend` and the token budget
- **Affected files:** none (`configs/qe_ai_research_anthropic.yaml` or `qe_ai_research_bedrock.yaml`)
- **Acceptance:** `python -m qe.ai probe --config <cfg> --allow-llm-spend` returns OK. Cost is recorded. No secret appears in the journal or the report.

## P1 — Core Architecture

### QE-AI-002 — First real-model research run on the first clean decision date
- **Priority:** P1 · **Dependency:** QE-AI-001 · **Complexity:** M · **Risk:** Low (advisory, weight 0)
- **Affected files:** outputs only: `journals/ai/`, `reports/qe-ai/`
- **Acceptance:** a FAST run and then a STANDARD run for `as_of = 2026-09-30` complete (first decision date past the cutoff + 90-day guard). `contamination_risk=false` on every signal. MALFORMED/BLOCKED rate and token cost are reported. `qe.ai fuse` in `AI_ADVISORY` shows the decision equal to the engine pick. A human reviews the bull/bear/critic output for evidence fidelity.

### QE-AI-003 — Sign off the forward AI shadow gate (or revise it), then start accrual
- **Priority:** P1 · **Dependency:** QE-AI-002 (sign-off must not happen on the fake backend) · **Complexity:** S · **Risk:** High if thresholds are tuned after seeing data
- **Affected files:** `configs/qe_ai_shadow_gate.yaml`, `qe/ai/shadow/`
- **Acceptance:** status `SIGNED_OFF` with a named human, committed **before** the first accrual run. Thresholds are unchanged after commit. One run counts per decision date.

### QE-ARCH-001 — ADR: the target link "Fusion → Quant Validation → Risk"
- **Priority:** P1 · **Dependency:** none (decision only) · **Complexity:** S · **Risk:** High (this is the governance boundary)
- **Affected files:** `memory/decisions.md`, `docs/architecture/ai-quant-boundary.md`, `docs/architecture/hybrid-ai-system.md`
- **Finding:** the target diagram puts Research Fusion upstream of the Risk Engine. ADR-043 deliberately ends fusion at reports and replaces the link with a forward shadow gate. The two must be reconciled in writing.
- **Acceptance:** the ADR states whether, and under what pre-registered evidence, an AI-weighted proposal may ever be passed to `qe.risk.evaluate`. Until then the target diagram is annotated "deferred by ADR-043". No code change.

### QE-ARCH-002 — Lifecycle enforcement at engine start
- **Priority:** P1 · **Dependency:** QE-ARCH-003 · **Complexity:** M · **Risk:** Medium (touches the engine start path, so `paper==sim` must be re-proven)
- **Affected files:** `qe/cli.py`, `qe/research/lifecycle.py`, `tests/qe/test_strategy_lifecycle.py`
- **Acceptance:** `qe paper` refuses a book whose strategy is not in state `PAPER` or later in the lifecycle ledger. `qe study` is unaffected. Parity is held at ₹0.00. Tests cover refusal and the happy path.

### QE-ARCH-003 — Enroll the existing books in the lifecycle ledger
- **Priority:** P1 · **Dependency:** none · **Complexity:** S · **Risk:** Low
- **Affected files:** `governance/strategy-lifecycle.jsonl` (new, append-only via `python -m qe lifecycle`)
- **Acceptance:** delivery, momentum and RPLITE are recorded at their true state with a named human approver and registry evidence. Eliminated families (consolidation memo) are recorded as `GRAVEYARD`.

## P2 — AI Research

### QE-AI-004 — Fundamentals source (PIT, quarantined)
- **Priority:** P2 · **Dependency:** a licensed or exchange source with filing timestamps · **Complexity:** L · **Risk:** Medium (look-ahead through restated numbers)
- **Affected files:** `qe/ai/tools/unavailable.py` → new `qe/ai/tools/fundamentals.py`, `qe/ai/corpus/` (or a sibling), `scripts/backtest/download_*`
- **Acceptance:** each fact carries `knowledge_ts = filing dissemination time`, restatements are versioned rather than overwritten, the data passes the quarantine trust-tier process, and PIT tests exist. The fundamental agent stops returning UNAVAILABLE.

### QE-AI-005 — Sentiment source or formal retirement
- **Priority:** P2 · **Dependency:** none · **Complexity:** S (retire) / L (build) · **Risk:** Low
- **Affected files:** `qe/ai/agents/sentiment.py`, `qe/ai/tools/unavailable.py`, `docs/architecture/hybrid-ai-system.md`
- **Acceptance:** an ADR either names a vetted PIT source or removes sentiment from `DIRECTIONAL` with a documented rationale.

### QE-AI-006 — Corpus versioning for backfilled announcements
- **Priority:** P2 · **Dependency:** none · **Complexity:** M · **Risk:** Medium (residual look-ahead in headline wording)
- **Affected files:** `qe/ai/corpus/{ingest,models,store}.py`, `scripts/backtest/download_nse_announcements.py`
- **Acceptance:** each document records `first_seen_at`, and a changed headline creates a new version. For backfilled history, research uses documents only where `first_seen_at ≤ cutoff`, or flags them `BACKFILLED`. Tests cover both.

### QE-AI-007 — Least-privilege credentials for the LLM backend
- **Priority:** P2 · **Dependency:** QE-AI-001 path chosen · **Complexity:** M · **Risk:** Medium
- **Affected files:** `infra/` (Terraform IAM role, Bedrock `InvokeModel` only), `docs/architecture/security-model.md` (T10)
- **Acceptance:** the Bedrock path runs under a role that can only invoke the configured model IDs, or the first-party key is scoped to a dedicated workspace with a spend limit.

## P3 — Quant Integration

### QE-QI-001 — Regime model decision (HMM vs the PIT SMA proxy)
- **Priority:** P3 · **Dependency:** QE-ARCH-001 · **Complexity:** L · **Risk:** Medium (overfitting)
- **Affected files:** `qe/research/regime.py`, a new `qe/research/regime_hmm.py` if approved, `requirements.txt`
- **Acceptance:** a pre-registered study compares a PIT-trained HMM with the SMA-200 proxy on an OOS window. If it is adopted, `hmmlearn` is pinned and the model artifact is content-hashed. Otherwise the target diagram is updated to "regime = PIT SMA proxy".

### QE-QI-002 — GBT quality scorer: build or retire
- **Priority:** P3 · **Dependency:** a positional strategy needing a quality filter; the Phase-9 dataset · **Complexity:** XL · **Risk:** High (leakage, overfitting)
- **Affected files:** `services/ai_engine/scorers/signal_quality_scorer.py` (v1, frozen) or a new qe module
- **Acceptance:** an ADR. The v1 scorer it targeted served retired intraday strategies, so the default recommendation is to retire it from the target diagram.

### QE-QI-003 — qe exposure parity with v1 (sector cap)
- **Priority:** P3 · **Dependency:** none · **Complexity:** M · **Risk:** Medium (a risk-control change needs paper==sim re-proof)
- **Affected files:** `qe/risk.py`, `tests/qe/test_risk_execution.py`
- **Acceptance:** an optional `max_sector_weight` check (off by default, keeping config hashes stable per ADR-042), fail-closed, with tests. Enabled only by a human-approved config rebind.

## P4 — Strategy Research

### QE-SR-001 — Hypothesis → formal spec → registered experiment
- **Priority:** P4 · **Dependency:** QE-ARCH-003 · **Complexity:** M · **Risk:** Medium (multiple testing)
- **Affected files:** `qe/ai/hypotheses/pipeline.py` (drafts only, unchanged), a new human-side template under `docs/strategy/`, `qe/research/registry.py`
- **Acceptance:** a human converts a draft into a pre-registered spec (data, universe, rule, gate, family count) before any backtest. AI still cannot write strategy code, run backtests or promote. Tests keep `qe.ai` unable to import `qe.research`.

### QE-SR-002 — Robustness stage in the discovery pipeline
- **Priority:** P4 · **Dependency:** QE-SR-001 · **Complexity:** M · **Risk:** Low
- **Affected files:** `qe/research/` (parameter-perturbation and sub-period checks)
- **Acceptance:** `VALIDATION → PAPER` in the lifecycle requires a robustness report (perturbation, sub-period, cost ×2) as evidence.

## P5 — Observability

### QE-OBS-001 — Real-run cost and quality dashboard
- **Priority:** P5 · **Dependency:** QE-AI-002 · **Complexity:** S · **Risk:** Low
- **Affected files:** `qe/ai/dashboard.py`, `qe/ai/reporting.py`
- **Acceptance:** the dashboard shows per-run cost ($), MALFORMED/BLOCKED/refusal rates per agent and prompt version, cache hit rate and p95 latency, all from the journal. No secrets.

## P6 — Testing

### QE-TEST-001 — Pin dev and test dependencies
- **Priority:** P6 (cheap; do early) · **Dependency:** none · **Complexity:** S · **Risk:** Low
- **Affected files:** `requirements-dev.txt` (currently empty)
- **Acceptance:** `pytest`, `hypothesis` and `ruff` are pinned, CI's `test-qe` installs from the file, and the local `pytest tests/qe` runs the fusion tests (not run in this audit because `hypothesis` was missing).

### QE-TEST-002 — First CI run of `test-qe`
- **Priority:** P6 · **Dependency:** operator approval to push the branch · **Complexity:** S · **Risk:** Low
- **Affected files:** `.github/workflows/ci.yml` (no change expected)
- **Acceptance:** the `test-qe` job is green on GitHub with no unexpected skips.

### QE-TEST-003 — Real-model contract tests (recorded)
- **Priority:** P6 · **Dependency:** QE-AI-002 · **Complexity:** M · **Risk:** Low
- **Affected files:** `tests/qe/ai/` (new, using recorded and redacted real responses as fixtures)
- **Acceptance:** recorded real outputs parse under every schema, refusals and over-length outputs map to BLOCKED/MALFORMED, and no test makes a network call.

## P7 — Documentation

### QE-DOC-001 — Refresh outdated architecture docs
- **Priority:** P7 · **Dependency:** none · **Complexity:** S · **Risk:** Low
- **Affected files:** `docs/architecture/{current-state,data-flow,security-model,ai-quant-boundary}.md`, `qe/ai/agents/news.py` (docstring only), `memory/open_tasks.md`
- **Acceptance:** every status claim matches [implementation-status.md](implementation-status.md).

### QE-DOC-002 — Write the missing inventory docs
- **Priority:** P7 · **Dependency:** none · **Complexity:** M · **Risk:** Low
- **Affected files:** new `docs/architecture/{current-trading-flow,current-risk-controls,model-inventory,strategy-inventory,backtest-audit}.md`
- **Acceptance:** each page is evidence-linked to code. The model inventory states plainly that HMM and GBT are stubs. The strategy inventory reconciles the consolidation memo with the lifecycle ledger.

## P8 — Optimization

### QE-OPT-001 — LLM cost tuning after the first real runs
- **Priority:** P8 · **Dependency:** QE-AI-002, QE-OBS-001 · **Complexity:** S · **Risk:** Low
- **Affected files:** `configs/qe_ai_research_*.yaml` (separate hash; never `RunConfig`)
- **Acceptance:** measured cost per STANDARD run (projected at $2–5 but unmeasured), a quick-tier model chosen on evidence, and the cache hit rate reported.

### QE-OPT-002 — Feature store consolidation
- **Priority:** P8 · **Dependency:** none · **Complexity:** L · **Risk:** Medium (parity drift)
- **Affected files:** `qe/strategy/factor_book.py`, `qe/ai/tools/market_data.py`, `qe/ai/tools/quant_signal.py`
- **Acceptance:** one PIT feature function per indicator, used by both the engine and qe.ai, with engine parity unchanged to ₹0.00.
