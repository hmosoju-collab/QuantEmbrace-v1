# First Real FAST Research Run — 2026-09-30 (Phase 2B)

> **Decision: PASS — READY FOR REVIEW** (one precondition exception and one data finding, both below).
> Run `ai-delivery-book-ai-research-anthropic-20261001T232846561328Z-a52bed-23fda557a65f`, executed by the operator in their own terminal on 2026-10-01 (the assistant never held the key). Research only: nothing downstream was activated.
> History: the first attempt stopped with `CREDENTIAL_MISSING`; the operator then approved four pre-run items (single bounded retry accepted, `information_set` manifest block added, `SKIPPED` vs `UNAVAILABLE` accepted, work committed as `8abb57a`), and ran the command.

## A. Preconditions

| Gate | Result |
|---|---|
| Dedicated, **newly rotated** Anthropic key | **EXCEPTION**: a key was used and the run authenticated, but the string pasted back to the assistant is **identical to the one exposed in chat earlier**, so it does not appear to have been rotated. It should be revoked now (see §K) |
| Key never printed/persisted/committed | PASS for all artifacts: no `sk-ant-usr-` prefix and no key-shaped string exists in any journal, report, cache, doc, config or source file (the only "sk-ant" hits are docs describing the secret scan). The key is in the chat transcript because it was pasted there |
| Provider / model / no AWS or Zerodha credential | PASS: Anthropic first-party, `claude-opus-5-5`, the command unset the AWS variables; no fallback exists |
| `--allow-llm-spend` | PASS (passed explicitly) |
| Pinned artifact | PASS: `nse-cal-v1`, snapshot `ds-55f743b2f32a4243` re-verified (0 problems, before and after the run), calendar `v1` digest `6c8f9f4e…` |
| Universe exactly the approved three | PASS: BHARTIARTL, KOTAKBANK, BAJFINANCE |
| No fallback / no new data / no VIX or news fetch | PASS: no fetch occurred; original lake, raw files, archive and corpus untouched |
| Budget | PASS: 10,719 tokens used of the 60,000 run cap; per-call cap 4,096 never reached (max 845 out) |

## B. Data contract as recorded in the run manifest (`RUN_MANIFEST.information_set`)

```
PRICE        = AVAILABLE_PIT_SAFE            (nse-cal-v1, ds-55f743b2f32a4243, staleness 0 sessions)
CALENDAR     = AVAILABLE                     (nse-session-v1, version v1, digest 6c8f9f4e99c6d8e4…)
VIX          = UNAVAILABLE_NOT_LOADED        (contract said UNAVAILABLE_STALE; see note)
NEWS         = UNAVAILABLE_NO_PIT_COVERAGE   (corpus latest per symbol 2026-07-14 / 07-14 / 07-09; 0 in window; absence is NOT "no news")
FUNDAMENTALS = UNAVAILABLE                   SENTIMENT = UNAVAILABLE
analysts_not_run_in_mode = [fundamental, news, sentiment];   every source: substituted=false, never neutral
```
VIX note: the pinned corrected lake holds no INDICES, so the run records "not loaded"; the original lake's VIX ends 2025-12-31 (documented in the preflight) but was deliberately not read. Both mean omitted, never neutral.

## C. Run configuration

Provider Anthropic first-party · model `claude-opus-5-5` (quick and deep) · `effort low` · config `configs/qe_ai_research_anthropic.yaml`, hash `23fda557a65f82c2…` · mode FAST · dataset `nse-cal-v1` · snapshot `ds-55f743b2f32a4243` · calendar `nse-session-v1` (`v1`) · cutoff 2026-09-30 15:30 IST · universe above · tickers masked in prompts (verified: 0 ticker strings in the 210-entry prompt/response cache) · seed 0 · code `8abb57a84e60` (clean) · tools version `qe_ai_tools/2` · corpus hash `336de7bb55a24493`.

## D. Provider execution

| | |
|---|---|
| Requests | **7** (regime ×1, technical ×3, risk ×3) = the expected count; 0 cache hits |
| Status / attempts / retries | all `OK`, 1 attempt each, **0 retries**, 0 failures, breaker never opened |
| Stop reasons | all `end_turn` |
| Tokens | **6,901 in / 3,818 out** (10,719 total) |
| Latency | 5.2–9.3 s per call, 43.6 s summed |
| Estimated cost | **about $0.10** (6,901 × $4/MTok + 3,818 × $20/MTok = $0.104), using the repository's price comment, which was not independently verified |
| Prompts | `regime/1` `11cebdbe…`, `technical/1` `8be28701…`, `risk/1` `b78d0933…` (hashes recorded in the manifest) |

## E. Analyst results

| Analyst | Ran? | Notes |
|---|---|---|
| regime (market level) | yes | score 0.55, confidence 0.45, label RISK_ON (R = 0.81). **It stated "No volatility evidence was supplied, despite the task requesting it"**, i.e. it acknowledged the missing VIX instead of inventing one |
| technical ×3 | yes | BHARTIARTL −0.20 (conf 0.45), KOTAKBANK 0.00 (0.30), BAJFINANCE −0.15 (0.45) |
| risk ×3 | yes | risk scores 0.35 / 0.60 / 0.50 (advisory; the authoritative veto is the deterministic one) |
| fundamental, news, sentiment | **no** (`SKIPPED` in FAST); their tool lookups are journaled `UNAVAILABLE` with reasons | no neutral value was invented: `ai_score` = the technical score alone |
| debate, synthesis | no (`SKIPPED`; FAST synthesizes deterministically, 0 LLM calls) | |

Content checks against the journaled evidence: the numbers quoted by the models match the supplied evidence values (for example BHARTIARTL 21d −3.0%, SMA50 gap −7.0%; BAJFINANCE RSI 34.3). Minor: some quoted values (e.g. BHARTIARTL `ret_21d`, `vol_63d`) were used in the text but not listed in `evidence_ids` (incomplete citation, not invention).

## F. ResearchSignal validation

| | |
|---|---|
| Produced | 3, all `research_signal/1`, re-validated from the journal with the full model validator (recomputed `ai_score`, contamination, point-in-time) |
| PIT | `information_cutoff` = `timestamp` = 2026-09-30 15:30 IST; 8 evidence items per signal, latest `knowledge_ts` = the cutoff, **none after it** |
| Contamination | 0/3 (decision date 2026-09-30 vs model cutoff 2026-06-30 + 90 d = 2026-09-28: a margin of two days) |
| Provenance | model version, prompt versions, data sources (`quant, risk, tech, tools:qe_ai_tools/2`), knowledge cutoffs recorded |
| Missing-source declaration | in the manifest (§B); per signal `fundamental/news/sentiment = SKIPPED` and their scores `None` |
| Execution-like fields | none: no order, quantity, side, broker, position or weight field exists on the schema |

## G. Security

No broker, risk, execution, AWS, shell, filesystem or tool access is possible from the model: no `tools` parameter is sent, and the AST boundary test (452 passing cases; the one failure is the known iCloud duplicate) is unchanged apart from the earlier approved calendar line. The only network destination was `api.anthropic.com`. Writes were confined to `journals/ai`, `reports/qe-ai`, `backtest-data/ai_cache`. No secret appears in any output (§A).

## H. Side effects

| | |
|---|---|
| Journals | +1 (`journals/ai` 6 → 7); +1 report directory (`signals.jsonl`, `summary.md`); prompt/response cache entries |
| Snapshots | none created; `ds-55f743b2f32a4243` re-verified (0 problems; manifest SHA-256 unchanged) |
| Datasets / calendar / configs | unchanged (no file in the corrected lake, original lake, raw, archive, corpus, `governance/calendars` or `configs` is newer than the run); git tree clean at `8abb57a` |
| Production / paper / lifecycle state | untouched; AI weight remains 0; no Fusion, risk, paper, live or broker activity |

## I. Test results (after the run)

| | |
|---|---|
| Existing known failure | `test_ai_boundary.py::…[qe/ai/llm/bedrock 2.py]` (iCloud duplicate, left as is) |
| New failures | **none** |
| Passed | full `tests/qe`: **906 passed, 1 failed, 0 skipped**; information-set 11, freshness 28, pinned source 16, agents 18, LLM 29, orchestration 15, schemas 14, fusion 22, engine-untouched 5; ruff clean |

## J. Decision

**PASS — READY FOR REVIEW**

## K. Findings for the reviewer

1. **Revoke the key.** The same key string was reused after being exposed in chat. Create a new one in a dedicated workspace with a spend limit and revoke this one before any further run.
2. **The price lake is unadjusted for corporate actions.** KOTAKBANK fell 80% in one day on 2026-01-14 (a split), BAJFINANCE 90% on 2025-06-16. The KOTAKBANK split is inside the 252-session window, so its `ret_252d` (−79%), `dd_252d`, `sma200_gap` and `max_dd_252d` evidence are artifacts, and the model flagged this ("a split … cannot be ruled out") but still produced a score of 0.00. KOTAKBANK's signal should not be read as research on the stock's trend. The BAJFINANCE split is outside every window used here. This predates the corrected lake (both lakes use raw Bhavcopy closes) and needs its own decision (adjustment source, or flagging).
3. The technical analyst is shown the book's own factor rank (`quant.q_score`, "in basket") and cites it, so part of its "opinion" restates the engine's factor (the known factor-parroting concern, ADR-043).
4. `summary.md` shows "Non-OK components: —" even though news/fundamental/sentiment are `SKIPPED`; the manifest, not that table, carries the declaration.
5. News coverage gap (no PIT news after 2026-07-14 for these symbols) and VIX remain open, as in the preflight.

This run does not promote anything to Fusion, risk, paper or live. Stopped for human review.
