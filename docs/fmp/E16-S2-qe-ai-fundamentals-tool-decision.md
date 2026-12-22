# E16-S2 — Decision memo: a `qe.ai` fundamentals tool in place of UNAVAILABLE

Written 2026-12-22. Story E16-S2 (docs/fmp/14), depends on E16-S1. This memo asks for a decision; it builds nothing. Implementation is a later round and is `[PLANNED — not yet implemented]`.

## 1. Today

| Where | What it does |
|---|---|
| `qe/ai/tools/unavailable.py` → `fundamentals(symbol)` | Always returns `ToolResult(status=UNAVAILABLE, reason="no fundamentals source in the lake (prices only); see ADR-043 / P9")` |
| `qe/ai/agents/fundamental.py` | The fundamental analyst. With no evidence it returns UNAVAILABLE and makes **zero** LLM calls (`qe/ai/agents/base.py` rule 1: never "analyse" from memory) |
| `qe/ai/orchestration/graph.py` → `_research_symbol` | Wires `"fundamental": (fundamentals(symbol),)`; every tool result passes `_assert_pit` (no evidence with `knowledge_ts` after the cutoff) |
| `qe/ai/orchestration/information_set.py` | Declares `fundamentals: UNAVAILABLE, "no fundamentals source"`, `substituted: False`, never treated as neutral |
| `qe/ai/hypotheses/pipeline.py` | Treats fundamentals as untestable today |

This is correct behaviour while no vetted source exists. It is the reason the fundamental analyst cannot hallucinate.

## 2. Rules any design must keep (ADR-043 and its addenda)

1. `qe.ai` is offline and advisory. No engine or trading module imports it.
2. `qe.ai` imports only an allowlist of `qe` modules (`tests/qe/ai/test_ai_boundary.py`: `qe.config`, `qe.journal`, `qe.data.lake|panel|snapshot|feed|session_calendar`, `qe.strategy.base`, `qe.universe`, `qe.clock`, `qe.version`). The top-level package **`backtesting` is banned**, so `qe.ai` cannot import `services/backtesting/fundamentals_loader.py` or `services/backtesting/pit.py`. `os.environ`, network modules and `subprocess` are banned too.
3. Tools are called by code, read only, and are point-in-time. The model receives evidence IDs and computed values, never a file path or a raw statement.
4. Contamination: a model evaluated at a date on or before its knowledge cutoff plus 90 days has seen the future. Such runs are flagged and carry no weight; historical backtests of AI scores are not evidence. **A fundamentals tool does not change this.** A model can remember reported earnings, so point-in-time evidence cannot stop leakage from the model's memory. Only forward (post-cutoff) runs can earn weight, through the unsigned shadow gate.
5. Default fusion `AI_ADVISORY`: AI weight 0. A new evidence source does not change any weight.
6. `qe.ai` has its own configs and hash (`configs/qe_ai_research.yaml`). `RunConfig` is not modified, so no book config hash moves (ADR-042).

From the point-in-time design (docs/fmp/11 section 4, `services/backtesting/pit.py`): every fundamentals row carries `available_at` and `available_at_quality` (`FILED`, `ANNOUNCED`, `FIRST_SEEN`, `ESTIMATED`, `NONE`). `ESTIMATED` and `NONE` are not backtest-eligible; loaders refuse them unless a study opts in and its journal records it. The research loader being written for E16-S1 (`services/backtesting/fundamentals_loader.py`, another agent, not reviewed) is snapshot-pinned and refuses `ESTIMATED`/`NONE` without opt-in.

## 3. Options

| | Option | How | For | Against |
|---|---|---|---|---|
| O1 | Keep UNAVAILABLE | No change | Correct today; zero risk; no LLM spend | The fundamental analyst never contributes, even once vetted data exists |
| O2 | `qe.ai` imports the research loader | `from backtesting.fundamentals_loader import …` | One implementation | **Rejected.** Breaks the import boundary (`backtesting` is banned) and ties the advisory layer to lab code |
| O3 | Exported evidence artifact | A script in `scripts/` (allowed to import `backtesting`) reads the pinned fundamentals snapshot through the research loader and writes a hashed JSONL file of eligible rows. `qe.ai` verifies the file's SHA-256 against its config and reads it with the standard library, the way the P9 corpus is loaded | No change to the boundary test; mirrors an existing pattern | A second artifact to keep in step with the lake; a stale export is easy to run against by mistake |
| O4 | A `qe` loader shared with the engine | E16-S1 builds `qe/data/fundamentals.py`: reads a pinned snapshot of `lake/fundamentals` (stored `available_at` and quality columns only; it recomputes no rule). Add `qe.data.fundamentals` to the `qe.ai` allowlist. New tool `qe/ai/tools/fundamentals.py` | One read path for `qe` strategies and `qe.ai`; snapshot pinning and provenance are the existing `qe.data.snapshot` mechanism | Changes the boundary test (a reviewed governance change); two readers of one table (`qe` and the research loader) that must agree |

## 4. Recommendation

**Decide O4 now as the design; keep O1 in force until all three triggers below hold. O3 is the fallback if the operator does not want the allowlist changed.**

Triggers for implementing:

1. E16-S1's `qe/data/fundamentals.py` exists and is approved, with a parity test against `services/backtesting/fundamentals_loader.py` on fixtures (the test may import both; `qe.ai` may not).
2. At least one fundamentals table is promoted in the registry (`governance/providers/fmp-datasets.toml`), by a person.
3. A research run would actually receive eligible rows. Today it would not: `qe.ai` runs on the NSE books, and Indian statements have no publication dates (`ESTIMATED`, refused) until the quarterly forward capture accrues `FIRST_SEEN` rows (E14-S1 refresh policy, `income_statement_bulk`). The US book (RPLITE) holds three ETFs, for which company fundamentals do not apply.

Trigger 3 is why this is low priority: built now, the tool would return UNAVAILABLE for nearly every NSE symbol for several quarters.

## 5. Tool design under O4

| Part | Design |
|---|---|
| Loading | `configs/qe_ai_research.yaml` gains an optional `fundamentals` block naming a snapshot id (pinned, verified like the price data source). Absent: the tool reports `UNAVAILABLE_NOT_LOADED`. `ResearchData` gains a `fundamentals` field; `ResearchDataAPI.fundamentals_for(symbol)` returns only rows with `available_at` ≤ the decision cutoff |
| Eligibility | `FILED`, `ANNOUNCED`, `FIRST_SEEN` only. **No opt-in path for `ESTIMATED` or `NONE` in `qe.ai`**: the opt-in exists for pre-registered studies, which record it in their journal; an advisory run has no such record |
| Trust tier | Only builds the registry marks `PROMOTED`. Whether `RESEARCH_ONLY` builds (all Indian statements) may be read is an open question for the operator (section 7) |
| Revisions | The highest revision whose own `available_at` is on or before the cutoff (doc 11 section 5); earlier revisions are never mixed in |
| Evidence | Computed by code, unitless where possible, so no currency conversion is needed: latest period end and its quality tier; revenue and net income growth, year on year, on matching fiscal periods; gross and operating margin; debt to equity; diluted EPS change; share count change. Each is one `Evidence` stamped with the row's own `available_at` as `knowledge_ts` (as news documents carry their own publication time), so `_assert_pit` checks it |
| Staleness | If the latest eligible period ended more than 200 days before the decision date: `UNAVAILABLE_STALE`, no evidence |
| `information_set` | Status from the existing vocabulary: `AVAILABLE_PIT_SAFE`, `UNAVAILABLE_NOT_LOADED`, `UNAVAILABLE_NO_PIT_COVERAGE`, `UNAVAILABLE_STALE`; plus the snapshot id and the count of rows refused by quality tier |
| LLM | Unchanged: the fundamental analyst sees evidence IDs and values; with no evidence it still makes zero calls |
| Versioning | `TOOLS_VERSION` → `qe_ai_tools/4`; the `qe.ai` config hash changes; no book config hash changes |
| Tests | Boundary test updated for the one new allowlist entry; a row with `available_at` one second after the cutoff is invisible; `ESTIMATED` rows are never returned; a stale period gives `UNAVAILABLE_STALE`; the analyst makes zero LLM calls when the tool is UNAVAILABLE; parity of `qe.data.fundamentals` with the research loader |

## 6. What it will not do

- It will not make historical AI runs evidence (rule 4).
- It will not give the AI weight in a decision (rule 5).
- It will not fetch anything. Transcripts and news stay with the corpus pipeline (`qe.ai corpus ingest`; E13-S1).
- It will not read FMP's raw responses or anything in quarantine: only a promoted, snapshot-pinned table.

## 7. Decisions requested from the operator

1. Approve O4 as the design (or choose O3, or O1 indefinitely).
2. Approve adding `qe.data.fundamentals` to the `qe.ai` import allowlist when E16-S1 lands.
3. May `qe.ai` read `RESEARCH_ONLY` fundamentals builds (Indian statements), with the run's `information_set` saying so? Recommendation: no, until `FIRST_SEEN` rows exist; then only those rows.
4. Confirm the 200-day staleness limit, or give another.
