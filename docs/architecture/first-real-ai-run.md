# First Real AI Research Run — Phase 2A Record

> **Status: BLOCKED. No real model was called, so no real model output exists.**
> Date 2026-10-01 · Branch `feature/hybrid-ai-research` @ `7b16627` · Spend **$0** (0 tokens).
> This document records the pre-run verification, the exact blockers and the prepared run plan. Sections about results (FAST, STANDARD, fusion, agents, tokens, latency, cost) say NOT RUN rather than leaving gaps. The next session fills them in, in this file, once the blockers clear.

## 0. Stop record

| Field | Value |
|---|---|
| **BLOCKED_AT** | Phase 2A step 5 (real-model probe). Steps 2–4 completed. |
| **REASON** | Three independent stop conditions: **(1)** credentials missing: no first-party Anthropic credential in the environment; **(2)** the only AWS identity able to call Bedrock is not least-privilege (AdministratorAccess), and Bedrock was already 403/404 for this account on 2026-09-26; **(3)** data provenance for `AS_OF = 2026-09-30` cannot be established: the NSE lake ends on **2026-07-14** |
| **EVIDENCE** | §2, §3.2 and §8 below |
| **REQUIRED_OPERATOR_ACTION** | §17 (four actions, in order) |

## 1. Run metadata (intended run)

| Field | Value |
|---|---|
| research_run_id | — (none created) |
| git_commit | `7b16627` (clean for `qe/`, `configs/`, `tests/`; the only tracked change this session is `requirements-dev.txt`) |
| AS_OF | 2026-09-30 (not altered) |
| Research configs | FAST: `configs/qe_ai_research_anthropic.yaml` (unchanged). STANDARD: no config exists yet; see §7 |
| Fusion config | `configs/research_fusion.yaml` (default `AI_ADVISORY`, `ai_weight 0`) |
| Shadow gate | `configs/qe_ai_shadow_gate.yaml`: **not touched**, still `status: DRAFT` |

## 2. Backend / model

| Item | Finding |
|---|---|
| Backends implemented | `fake` · `bedrock` (`qe/ai/llm/bedrock.py`, SDK Bedrock Mantle client) · `anthropic` (`qe/ai/llm/anthropic_api.py`, first-party). Both real backends share `qe/ai/llm/messages.py`. **No new provider was written.** |
| Chosen path | **Option A, first-party `anthropic`**: `claude-opus-5-5`, `effort: low`, knowledge cutoff 2026-06-30, guard 90 days, FAST, 3 symbols, 60k-token budget |
| SDK | `anthropic` 1.8.0 is installed in the local 3.11 interpreter |
| Network | `api.anthropic.com` reachable (HTTP 401 with **no credential sent**, 84 ms). The Bedrock hosts resolve |
| Option A credential | **Missing.** `ANTHROPIC_API_KEY` / `ANTHROPIC_AUTH_TOKEN` are unset, and the `ant` CLI is not installed |
| Option B credential | **Rejected under the least-privilege rule.** The default AWS identity is IAM user `algo-trading-learner` with **AdministratorAccess** attached. A second profile, `quantembrace-backtest`, resolves to `quantembrace-terraform`; its policies could not be inspected (the read was denied by the session's permission guard) and were not pursued. Its name indicates an infrastructure identity, not a dedicated invoke-only role. The account itself returned 403/404 for every Claude model on 2026-09-26 (ADR-043 addendum 2). **The Bedrock probe was not re-attempted:** running it would hand Administrator credentials to the AI process, and retrying a 403 entitlement error is not a fix |

## 3. Pre-run security verification (step 4)

### 3.1 Code-level (static; re-verified this session)

| Capability | Result | Evidence |
|---|---|---|
| Broker / order / execution | **No path.** `qe.ai` cannot import `qe.engine`, `qe.execution`, `qe.risk`, `qe.cli` or `qe.research`; no importer of `qe.ai` exists outside `qe/ai` and its tests | `tests/qe/ai/test_ai_boundary.py` (446 cases pass; see §11), `test_ai_engine_untouched.py` (5 pass) |
| Risk mutation | **No path.** Fusion writes only `reports/qe-ai/` | `qe/ai/fusion/view.py` via `safe_write_path` |
| LLM tool access | **None.** Code calls the tools and the model gets evidence values; no `tools` parameter is sent | `qe/ai/agents/base.py`; `qe/ai/llm/messages.py` (ADR-043 add. 3: "no tools") |
| Shell | **None.** No `subprocess`, `os.system`, `eval` or `exec` in `qe/ai` | grep |
| AWS / DynamoDB / S3 | **None in code.** `boto3` and `botocore` are banned in `qe.ai` | allowlist test |
| Environment / credentials | `qe.ai` contains no `os.environ`, `getenv` or `dotenv`; the SDK resolves the key itself | grep (0 hits) |
| File writes | Only `journals/ai`, `reports/qe-ai`, `backtest-data/ai_cache`, `backtest-data/ai_corpus`; `paper-*` names and symlink escapes are refused | `qe/ai/paths.py:safe_write_path` |
| Paid calls | Refused without `--allow-llm-spend` (exit 2) | `qe/ai/llm/__init__.py:build_client` |

### 3.2 Process-level (what a `python -m qe.ai` process would inherit)

| Check | Result |
|---|---|
| Broker / AWS / Anthropic variables in the shell environment | **None** (names checked, values never read). Only an unrelated Claude Code messaging token is present |
| Repository `.env` | Exists and is gitignored. **Not opened.** Nothing in `qe.ai` or the Anthropic SDK loads it |
| `~/.aws/credentials` | Present (Administrator default profile). The **first-party** backend never consults it. The **Bedrock** backend would load it through the SDK's AWS chain, and that is why Option B is rejected until an invoke-only identity exists |
| Limitation | The write and import guards are in-process controls. They are not an OS sandbox: the Python process runs as the operator's user. For the first real run, run `qe.ai` in a shell that exports **only** `ANTHROPIC_API_KEY` (no AWS profile and no broker variables) |

Verdict: **at code level the boundary holds for a real run.** At process level it holds for Option A. It does **not** hold for Option B with the current AWS identities.

## 4. Data snapshot

**No snapshot was taken** (no research run). The read-only readiness check for the intended run found:

| Input | Coverage on 2026-10-01 | Effect on `AS_OF = 2026-09-30` |
|---|---|---|
| NSE EQ OHLCV lake (`backtest-data/lake/ohlcv/market=NSE/segment=EQ`) | 2,692 symbols have a 2026 file; **latest bar 2026-07-14 15:30 IST in every file**; 0 files reach 2026-09-30. Raw bhavcopy: last `ingest_date=2026-07-15`. 0 iCloud-evicted (`dataless`) 2026 files | **Blocker.** See §8.1 |
| INDIAVIX index series (`segment=INDICES/symbol=INDIAVIX`) | Latest year file is **2025** | VIX evidence would be UNAVAILABLE (`index_series` never forward-fills) |
| NSE announcements corpus (`backtest-data/ai_corpus/curated/announcements.jsonl`) | 307 documents, `knowledge_ts` from 2026-06-10 to **2026-09-25 17:23 IST** | For the 30-day window ending 2026-09-30, **2026-09-26 → 09-30 is missing** |

## 5. FAST results

**NOT RUN** (blocked at §0).

## 6. STANDARD results

**NOT RUN.** Preparation notes:
- The CLI has **no mode override** (`qe/ai/cli.py:32-40`). STANDARD needs a separate config: a copy of `qe_ai_research_anthropic.yaml` with `research_mode: STANDARD` and its own `name`. Only the mode changes, so model, prompt versions, cutoff and `as_of` stay identical. The new file gets its own config hash (`exclude_none`; no `RunConfig` hash moves, per ADR-042). Creating it is a config change, so it is left for operator approval.
- Budget: STANDARD makes ≤ 6 calls per symbol plus 1 regime call. With 3 symbols that is about 19 calls. Opus 5.5 thinking tokens are billed as output, and the 60k `max_run_tokens` is enforced on actual usage. The budget may run out before the last symbol; if it does, the remaining components report UNAVAILABLE (fails safe, but the comparison is incomplete). Decide the STANDARD budget before the run.

## 7. Fusion results

**NOT RUN.** When run, the command is `python -m qe.ai fuse --research journals/ai/<run_id>.jsonl` (default config `research_fusion.yaml`, `AI_ADVISORY`, context `shadow`). Expected: `final_decision == quant_decision` for every row (weight 0, parity-tested in `test_ai_fusion_parity.py`).

**AI → ResearchSignal → Fusion STOPS HERE.** Fusion writes `reports/qe-ai/<run_id>/fusion-*.{md,jsonl}` and nothing else. No code path connects it to quant validation, `qe.risk`, `qe.execution` or a broker. Section §3.1 verified this, and it is unchanged by this phase.

## 8. Evidence audit (pre-run assessment; no evidence items exist yet)

### 8.1 Blocker: a 2026-09-30 run today would not be a 2026-09-30 run

`run_research` resolves the decision row with `ResearchDataAPI.at(panel, knowledge_ts(as_of))` (`qe/ai/orchestration/graph.py:106-108`), which returns **the last row knowable at `as_of`**. With the lake ending 2026-07-14:

| | Requested | What the code would actually use |
|---|---|---|
| `as_of` | 2026-09-30 | 2026-09-30 (journaled) |
| `decision_date` | 2026-09-30 | **2026-07-14** (journaled in `RUN_MANIFEST`) |
| `information_cutoff` | 2026-09-30 15:30 IST | **2026-07-14 15:30 IST** |
| `contamination_risk` | false (2026-09-30 > 2026-06-30 + 90 days) | **true for every signal** (2026-07-14 ≤ 2026-09-28) |

The run would not crash. It would quietly produce a run that is **contaminated and 11 weeks stale**. That defeats the purpose of the validation, and the instruction "do not alter the cutoff" rules it out. **Finding (not fixed):** `run_research` has no guard that refuses when `as_of − decision_date` exceeds a tolerance. The journal records both dates, so the gap is detectable, but nothing refuses the run. This is a candidate engineering task; see §18.

### 8.2 Look-ahead exposure by evidence class (for the real run, once the data is refreshed)

| Evidence class | Timestamp rule (code) | Existed by the cutoff? | Historical version? | Assessment |
|---|---|---|---|---|
| Prices / technical (`market_data`, `quant_signal`) | `knowledge_ts = bar date @ 15:30 IST close` (`tools/pit.py:knowledge_ts`) | Yes for the closing price. **Caveat:** the official bhavcopy *file* is published after the close (evening IST), so the record is stamped earlier than the file became available. This is the engine-wide close convention, not AI-specific | Bhavcopy is not revised in practice; the lake snapshot hash pins the bytes | PROTECTED (with the close-convention caveat) |
| Regime (`regime`) | PIT top-100 by trailing turnover; SMA-200 proxy; INDIAVIX only if its last row equals the decision date | Yes | Same as prices | PROTECTED. VIX is currently UNAVAILABLE (2025 is its last year) |
| Risk metrics (`risk`) | Same panel slice | Yes | Same | PROTECTED |
| NSE announcements (`news`) | `knowledge_ts = max(dissemination, announcement)`; a date-only item counts as 23:59:59 IST; window `(cutoff − 30 days, cutoff]` | Yes, enforced by `documents_for` and by the `ResearchSignal` validator (`LookaheadViolation`) | **Depends on `fetched_at` versus the cutoff.** The current corpus was fetched 2026-09-26, *before* a 2026-09-30 cutoff, so its wording cannot include post-cutoff revisions. The missing 09-26 → 09-30 documents, if fetched now, would have `fetched_at` **after** the cutoff, and an amendment between publication and fetch cannot be ruled out. The corpus does not version text, and NSE does not expose revision history through this feed | **LOOKAHEAD_RISK_UNRESOLVED** for any document with `fetched_at > information_cutoff` (low risk, about a 1-day gap if fetched promptly, but unresolved). Documents fetched before the cutoff: PROTECTED |
| Fundamentals | No source; the tool always returns UNAVAILABLE and the agent makes 0 LLM calls | — | — | Nothing can leak (and nothing is learned) |
| Sentiment | Same | — | — | Same |
| Model memory | `contamination_risk` is computed from the configured knowledge cutoff + 90 days | Not controllable | n/a | **Not automatically safe on 2026-09-30.** The guard depends on the published *training-data* cutoff being accurate for this model, which is an external claim. Masked tickers reduce, but do not remove, the chance the model recognises a stock from its return profile. The flag prevents contaminated signals from carrying weight; it cannot stop the model from reasoning with prior knowledge |

## 9. Look-ahead findings

1. **Blocker:** lake staleness turns a 2026-09-30 request into a contaminated 2026-07-14 run (§8.1).
2. **LOOKAHEAD_RISK_UNRESOLVED:** any announcement with `fetched_at > information_cutoff`. The fix is procedural: fetch promptly and record `fetched_at`. A text-versioning control is task QE-AI-006 in [remaining-tasks.md](remaining-tasks.md).
3. **Not automatically safe:** model memory (§8.2, last row).
4. **Caveat:** the close-price stamp precedes bhavcopy publication. This is an engine-wide convention.

## 10. Agent-by-agent findings

**NOT ASSESSED.** No real output exists, and fake-backend output says nothing about model quality. Static facts that the real run should confirm:
- **Fundamental / sentiment:** return UNAVAILABLE with **0 LLM calls**, so a model is never asked to invent fundamentals (`tools/unavailable.py`; tested).
- **News:** receives only headline + category for ≤ 5 documents inside the window. Docstring in `qe/ai/agents/news.py` is stale ("No news source exists").
- **Regime:** the evidence comes from an SMA-200 proxy. The prompt contains no HMM claim, so whether the model *describes* it as an HMM can only be checked on real output.
- **All agents:** may cite only allow-listed evidence ids. An unknown id is MALFORMED, then one corrective retry. Order or live-trading language is BLOCKED.

## 11. Security verification

No real run took place, so there is no post-run state to verify. The boundary was re-verified on the current tree:

| Suite | Result |
|---|---|
| `tests/qe/ai` (working tree, duplicate test modules not collected) | **695 passed, 1 failed** |
| ↳ the failure | `test_ai_boundary.py::test_qe_ai_imports_only_the_allowlist[qe/ai/llm/bedrock 2.py]`. The test **correctly** flags the untracked iCloud duplicate importing `anthropic` outside the two allow-listed files. It is not an application regression, and the test was not changed. Fix: approve the removal in [icloud-cleanup-plan.md](icloud-cleanup-plan.md) |
| `test_ai_fusion.py` | **22 passed** (previously a collection error: `hypothesis` missing; now declared in `requirements-dev.txt` and installed) |
| `test_ai_fusion_parity.py` | 2 passed |
| `test_ai_boundary.py` | 446 passed, 1 failed (the duplicate, as above) |
| `test_ai_engine_untouched.py` | 5 passed (book-state hashes unchanged) |
| **Committed tree** (`git archive HEAD`, 0 duplicates), full `tests/qe` | **619 passed, 0 failed, 0 errors, 2 skipped**. The skips are the CI-sanctioned "no local book state" ones, because `backtest-data/` is not in git |

No AI journal, report, cache entry or lake snapshot was written this session (verified: the newest `journals/ai/*` and `lake/_snapshots/*` predate it).

## 12. Token usage

**0.** No real call was made. Previous real attempts (2026-09-26, Bedrock) also used 0 tokens (403/404).

## 13. Latency

NOT MEASURED. The only measurement is network reachability: `api.anthropic.com` answered in 84 ms with HTTP 401 and no credential.

## 14. Cost

**$0.** Note for the real run: `qe.ai` journals tokens but **computes no $ cost**; nothing in `qe/ai` prices tokens. Cost must be derived from the journal's token counts and the provider's published prices. The config comment "$4/$20 per MTok" is the repository's own figure and was **not verified** in this session.

## 15. Errors / refusals

None recorded, because no call was made. The probe (`qe/ai/probe.py`) checks only connectivity, model id, stop reason, tokens and latency. The other behaviours on the Phase 2A list are covered by fake-runtime tests (`test_ai_llm.py`, `test_ai_probe.py`):

| Behaviour | Covered by test? | Exercised by the real probe? |
|---|---|---|
| Timeout | Yes | Only if the endpoint times out |
| Malformed output (corrective retry, then MALFORMED) | Yes | No; observe passively in the run journal |
| Refusal (`stop_reason=refusal` → BLOCKED, no retry) | Yes | No. Deliberately eliciting a refusal is not an appropriate test |
| Circuit breaker | Yes | No; observe passively |
| Prompt / journal redaction | Yes | Check the real journal with `grep` for key-shaped strings after the run |

## 16. Reproducibility information (for the real run)

Every research run journals: `config_hash` (own hash, `exclude_none`), `code_sha`, `data_snapshot_id` (SHA-256 manifest of every lake file read), `as_of`, `decision_date`, `information_cutoff`, model id, `prompt_version`, `prompt_hash`, per-call tokens, latency, status and cache flag, plus `TOOLS_VERSION = qe_ai_tools/2` (the "feature version"). FAST and STANDARD must be run against the **same** lake state; fusion refuses if the lake changed after the snapshot. Real model output is not bit-reproducible (no sampling controls on Opus 5.x). Reproducibility therefore comes from the content-addressed response cache (`backtest-data/ai_cache`), not from re-calling the model.

## 17. Remaining blockers and REQUIRED_OPERATOR_ACTION (in order)

1. **Credential (Option A, recommended):** create an Anthropic API key in a **dedicated workspace with a spend limit**. Export it **only** in the shell that runs `qe.ai`, a shell with no AWS profile and no broker variables. Never put it in a file in the repository. *(Option B instead requires an AWS identity with only `bedrock-mantle:CreateInference` on the model ARN, and Anthropic model access enabled for the account. Do not use `algo-trading-learner`.)*
2. **Data (data-only; does not touch paper state):** refresh the NSE lake through **2026-09-30**. `download_bhavcopy.py` needs explicit `--start 2026-07-15 --end 2026-09-30` (ADR-042 sharp edge). Refresh INDIAVIX as well, run the iCloud `dataless` check, and approve this as a lake update separate from the paper cadence.
3. **Corpus:** fetch NSE announcements for **2026-09-26 → 2026-09-30** as soon as possible, then `python -m qe.ai corpus ingest`. Accept that those documents carry `LOOKAHEAD_RISK_UNRESOLVED` (fetched after the cutoff), or exclude them.
4. **Hygiene:** approve at least the removal of `qe/ai/llm/bedrock 2.py` (plan §5), so the boundary suite passes in the working tree before the real run.

Prepared run sequence, to execute **only** after 1–4 are done:
```bash
python -m qe.ai probe    --config configs/qe_ai_research_anthropic.yaml --allow-llm-spend
python -m qe.ai research --config configs/qe_ai_research_anthropic.yaml --as-of 2026-09-30 --allow-llm-spend   # FAST
# STANDARD: needs an approved copy of the config with research_mode: STANDARD (see §6)
python -m qe.ai fuse     --research journals/ai/<run_id>.jsonl          # default AI_ADVISORY, context shadow
python -m pytest tests/qe/ai -q -p no:cacheprovider                     # post-run boundary re-check
```
Before trusting either run, check that `RUN_MANIFEST.decision_date == 2026-09-30` and that `contamination_risk == false` on every signal.

**Separate track, reported only:** the `qe` paper books (`backtest-data/paper_book/qe_{delivery,momentum}-book-paper_state.json`) still show `last_rebalance: null`, seed cash ₹10,00,000 and last modification 2026-07-15. No paper session has run since 2026-07-15, so the Jul-31, Aug-31 and Sep-30 rebalances were missed. The lake staleness in §4 has the same root cause: the cadence's first step (lake refresh) has not run since 2026-07-15. This phase changed nothing on that track.

## 18. Recommendation for the next engineering step

Once the operator actions above are complete, run the prepared FAST probe-and-run sequence for 2026-09-30, after first checking that `decision_date` resolves to 2026-09-30. The single engineering change this record supports is a **fail-closed staleness guard in `run_research`**: refuse, before building any LLM client, when the resolved `decision_date` is more than a small tolerance (for example 5 trading days, matching fusion's `max_data_age_days`) before `as_of`, and say so in the error. §8.1 shows the current code would silently turn a requested 2026-09-30 run into a contaminated 2026-07-14 run and spend money on it. The guard is a few lines in `qe/ai/orchestration/graph.py` plus a test. It touches no frozen file, no engine path and no config hash. **Not implemented; awaiting approval.**
