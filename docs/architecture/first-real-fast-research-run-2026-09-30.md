# First Real FAST Research Run — 2026-09-30 (Phase 2B)

> **Decision: STOP — CREDENTIAL_MISSING.** The run was **not executed**. No request was made to any provider, no LLM client was created, $0 spent, and nothing was written (no journal, report, cache entry, snapshot or config change).
> The rotated Anthropic key is not available to this session (`ANTHROPIC_API_KEY` / `ANTHROPIC_AUTH_TOKEN` unset, no `ant` login). Presence was checked only; no value was read, `.env` was not opened, and no AWS or Zerodha credential was used or substituted.
> Everything that could be verified offline was verified, and four items need a decision before the run (§K).

## A. Preconditions

| Gate | Result |
|---|---|
| Rotated dedicated Anthropic key available | **FAIL** — not present in this session (CREDENTIAL_MISSING) |
| Provider / model | PASS (offline): Anthropic first-party, `claude-opus-5-5` (`configs/qe_ai_research_anthropic.yaml`); no fallback exists in the backend |
| `--allow-llm-spend` required | PASS: enforced by `require_spend_allowed` before any data or client work |
| Pinned dataset verified | PASS: `nse-cal-v1` resolved read-only; snapshot `ds-55f743b2f32a4243` re-verified (full re-hash) |
| Calendar | PASS: `nse-session-v1` (version `v1`), digest `6c8f9f4e99c6d8e4…` matches the snapshot's recorded digest |
| Decision date / cutoff | PASS: `actual_price_date` 2026-09-30, cutoff 2026-09-30 15:30 IST, staleness 0 sessions |
| No fallback to the old lake | PASS: configured `data_source` makes any pin failure a refusal; a real backend without one is refused |
| Universe exactly the approved three | PASS: the resolver yields `BHARTIARTL, KOTAKBANK, BAJFINANCE` (engine basket top 3, `max_symbols 3`, no extra symbols) |
| Budget and call bound | PASS (see §C): 7 expected calls, run cap 60,000 tokens, per-call cap 4,096 |
| No automatic retry | **CONFLICT** — see §K.1 |
| Explicit missing-source declarations in the journal | **PARTIAL** — see §K.2 |

## B. Data contract (as approved)

```
PRICE        = AVAILABLE_PIT_SAFE   (nse-cal-v1, ds-55f743b2f32a4243)
CALENDAR     = AVAILABLE            (nse-session-v1, version v1)
VIX          = UNAVAILABLE_STALE    (series ends 2025-12-31; not refreshed)
NEWS         = UNAVAILABLE_NO_PIT_COVERAGE  (no corpus coverage after 2026-07-14 for these symbols; nothing fetched)
FUNDAMENTALS = UNAVAILABLE          (no source)
SENTIMENT    = UNAVAILABLE          (no source)
```
No unavailable source may be treated as neutral. Verified in code: a missing analyst is excluded from `ai_score` (mean over OK directional analysts only), never scored as 0.

## C. Run configuration (verified offline)

| Item | Value |
|---|---|
| Provider / model | Anthropic first-party / `claude-opus-5-5`, `effort low`, no sampling parameters, no tools |
| Config hash | `23fda557a65f82c2b9cae50000095994967e59897db5f827502b37ce37b97621` |
| Mode | FAST: analysts per symbol `(technical, risk)`, 0 debate rounds, no critic, deterministic synthesis (no LLM) |
| Expected provider calls | **7** = regime ×1 + 3 symbols × 2 analysts |
| Budget | run cap 60,000 tokens; per-call 4,096; worst case reserved with no retry 28,672; timeout 60 s; breaker 3; cache on (`backtest-data/ai_cache`, an allowed AI path) |
| Worst-case cost | 7 calls × 4,096 output tokens ≈ 28.7k output tokens ≈ **$0.57** at the repository's price comment ($4 / $20 per MTok, **unverified**); with one retry each, capped by the 60k run budget ≈ $1.15. A healthy run should cost cents (the probe used 21 in / 4 out tokens) |
| Command (not run) | `python -m qe.ai research --config configs/qe_ai_research_anthropic.yaml --as-of 2026-09-30 --allow-llm-spend` (key supplied only through the environment of the operator's restricted shell) |
| Code version | `7b166277ce72-dirty` (the working tree has uncommitted approved work; see §K.4) |

## D. Provider execution

Not executed: 0 requests, 0 tokens, $0, no latency, no stop reason, retry count n/a.

## E–F. Analyst results and ResearchSignal validation

Not produced. Expected shape from the code: technical, risk and the market-level regime analyst run; news, fundamental and sentiment are `SKIPPED` in FAST (their tool lookups are journaled as `UNAVAILABLE`); `ai_score` = technical score alone.

## G. Security

No run occurred, so no runtime evidence. Static state is unchanged: the model has no tool surface; `qe.ai` cannot import broker, engine, risk, execution, AWS, shell or network modules (449 boundary cases pass; the one failure is the known iCloud duplicate); writes are confined to `journals/ai`, `reports/qe-ai`, `backtest-data/ai_cache`, `backtest-data/ai_corpus`.

## H. Side effects

None: `journals/ai` still holds 6 files; the pinned artifact, calendar, snapshots, original lake and configs are unchanged; no production, paper or lifecycle state was touched.

## I. Tests

Not re-run for this task (no code changed). Last results: full `tests/qe` 892 passed, 1 failed — the known iCloud duplicate `qe/ai/llm/bedrock 2.py` (unchanged, not "fixed"); no new failures.

## J. Decision

**STOP — CREDENTIAL_MISSING**

## K. Decisions needed before the run

1. **Retries.** The existing config has `budget.max_retries: 1` (one retry per agent on timeout or malformed output, plus provider retries through the gateway), so "no automatic retry" is not true as configured. Setting it to 0 changes the config hash and was forbidden here. Options: (a) accept the existing single bounded retry and report the retry count, or (b) approve a separate config with `max_retries: 0`. Cost stays bounded by the 60k cap either way.
2. **Missing-source declarations.** The journal already records news, fundamentals and sentiment as `UNAVAILABLE` (per-symbol `TOOL_CALL` events with reasons) and records the pin, snapshot, calendar version and digest in `RUN_MANIFEST`. It does **not** record VIX at all (the regime tool silently omits it), and the news reason reads "no announcements in the window", not `UNAVAILABLE_NO_PIT_COVERAGE`. Satisfying "the manifest must explicitly preserve the unavailable status and reason" needs a small additive code change (an `information_set` block in the manifest); you also said not to change FAST semantics. Options: (a) approve that additive manifest change, or (b) run as implemented and carry the declarations in this report only.
3. **`SKIPPED` versus `UNAVAILABLE`.** Excluded analysts are recorded as `SKIPPED` (not part of FAST), while the sources are `UNAVAILABLE`; both are non-neutral and exclude the analyst from `ai_score`. Please confirm that distinction is acceptable.
4. **Reproducibility stamp.** The run would be stamped `-dirty`. Committing the approved work first (your decision; nothing was committed) would give a clean, reproducible `code_sha`.

**Next action (operator):** decide §K.1–K.4, then run the §C command once in a restricted shell holding only the rotated key (or start Claude Code from a shell where it is exported, so it can run the command without seeing the key). Nothing further was started: no Fusion, risk, paper, live or broker activity.

## L. Operator approvals and pre-run changes (2026-10-01, after the STOP above)

The operator approved all four §K items (read as the proposed options). Status:

| § | Approval | Done |
|---|---|---|
| K.1 retries | accept the existing `max_retries: 1`; the retry count is reported after the run | yes (no config change) |
| K.2 declarations | additive `information_set` block in `RUN_MANIFEST` | **implemented**: `qe/ai/orchestration/information_set.py` (+ one call in `graph.py`); descriptive only: no analyst, prompt, score or evidence changed; 11 new tests; FAST semantics unchanged (component statuses and `ai_score` asserted) |
| K.3 SKIPPED vs UNAVAILABLE | acceptable | recorded: the manifest lists `analysts_not_run_in_mode` and each source's `consumed_by_mode` |
| K.4 clean stamp | commit the approved work first | see the commit note below |

Offline preview of the declaration on the real pinned data (no client, no journal): price `AVAILABLE_PIT_SAFE` (`nse-cal-v1`, `ds-55f743b2f32a4243`), calendar `AVAILABLE` (`v1`), news `UNAVAILABLE_NO_PIT_COVERAGE` with per-symbol latest document dates (2026-07-14 / 07-14 / 07-09, 0 in the window) and the note that absence is not evidence of no news, fundamentals and sentiment `UNAVAILABLE`, all `substituted: false`.

**One honest difference from the contract:** VIX is declared `UNAVAILABLE_NOT_LOADED`, not `UNAVAILABLE_STALE`. The pinned corrected lake holds no INDICES, so the run cannot see that the original lake's VIX ends 2025-12-31, and it will not read the original lake to find out. Both are "unavailable, omitted, never neutral"; the 2025-12-31 end date is documented in `research-information-set-preflight-2026-09-30.md`.

Tests after the change: full `tests/qe` **906 passed, 1 failed** (the known iCloud duplicate `qe/ai/llm/bedrock 2.py`, unchanged); ruff clean.

**Still blocking the run: the Anthropic key is not available to this session** (CREDENTIAL_MISSING). Decision remains **STOP — CREDENTIAL_MISSING** until the run is executed with the key in the environment.
