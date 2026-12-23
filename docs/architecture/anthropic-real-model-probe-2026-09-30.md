# Anthropic Real-Model Probe — 2026-10-01

> **Result: SUCCESS (second attempt, operator-run).** The first attempt, by the assistant, stopped with `CREDENTIAL_MISSING` and made no request (§1, §5). The operator then ran the probe in their own terminal with a key supplied through the environment (§9). One request, `stop=end_turn`, 21 input / 4 output tokens, 2,201 ms.
> No substitute credential (AWS/Bedrock, Zerodha) was used, no model or provider was substituted, and no configuration was changed.

## 1. Credential check (presence only; values never read)

| Mechanism the SDK resolves | State |
|---|---|
| `ANTHROPIC_API_KEY` | not set |
| `ANTHROPIC_AUTH_TOKEN` | not set |
| `ant auth login` profile (`ant` CLI, `~/.config/anthropic`, `~/.anthropic`) | not present |
| Repository `.env` | not opened (nothing in `qe.ai` reads it) |

The credential is resolved by the SDK itself; `qe.ai` bans `os.environ` and never handles a key. Nothing about a credential was written anywhere.

## 2. Configuration confirmed (existing, unchanged)

| Item | Value |
|---|---|
| Provider / backend | Anthropic first-party Messages API (`backend: anthropic`, `qe/ai/llm/anthropic_api.py`, SDK 1.8.0 installed) |
| Model | `claude-opus-5-5` (quick and deep tier); no substitution |
| Endpoint type | `api.anthropic.com` (reachable earlier with no credential: HTTP 401) |
| Config | `configs/qe_ai_research_anthropic.yaml` |
| Config hash | `23fda557a65f82c2b9cae50000095994967e59897db5f827502b37ce37b97621` |
| Timeout | 60 s; SDK retries disabled (`max_retries=0`) |
| Run budget / per-call cap (research) | 60,000 tokens / 4,096 per call |
| Settings | `effort: low`; temperature is **not** forwarded (Opus 5.x rejects sampling parameters); no tools are declared |
| Spend gate | `--allow-llm-spend` required; verified this session: the probe **without** the flag exits 2 with `REFUSED: backend=anthropic makes paid LLM calls` before any client is built |

## 3. What the existing probe would send (bounded, non-financial)

`python -m qe.ai probe --config configs/qe_ai_research_anthropic.yaml --allow-llm-spend` (`qe/ai/probe.py`):

| Item | Value |
|---|---|
| System / prompt | `Reply with the single word: ok` / `ping` (deterministic, non-financial; expected response `ok`) |
| `max_tokens` (hard output cap) | **256** (room for always-on thinking; `effort low`) |
| Input size | a few tens of tokens |
| Requests | **exactly one**; the probe calls the client directly (no gateway, no retry loop); a failure is reported once and the command exits |
| Cost bound | at most 256 output tokens plus a few input tokens; the repository's own comment prices the research tier at $4/$20 per MTok (not verified here), so the ceiling is about half a cent |
| Recorded after the call | input/output tokens, latency, `stop_reason`, and on failure only the exception type and HTTP status (provider messages are never printed) |

The requested wording `Return exactly the word: PONG` differs from the existing probe's `ping`/`ok`. The existing probe was used as the specified "smallest supported by the existing backend"; changing it would be a code change and was not made. Either prompt carries no market data, portfolio, credential, trading, broker, personal, universe, news or VIX content.

**Not computed:** input/output token counts and estimated cost are unavailable, because no request was made.

## 4. Isolation (verified offline, statically and by test)

- The probe path imports only `qe.ai.config` and `qe.ai.llm`. It never calls `load_research_data`, the calendar, the corpus or any snapshot code, so it **cannot read `nse-cal-v1`**. The research config's `data_source` block is parsed but not used by `probe`.
- No journal or report: `journals/ai` still has 6 files, unchanged.
- The model has no tool surface (no `tools` parameter is ever sent), and `qe.ai`'s AST boundary test still bars broker, engine, risk, execution, AWS, shell and network imports. The allowlist was not touched by this task.
- No ResearchSignal, fusion, analyst, research graph, risk, lifecycle or paper state was involved.

## 5. Failure classification

**`CREDENTIAL_MISSING`.** Provider error: none (no call). Nothing was retried, no provider or model switched, no configuration modified.

## 6. Tests executed (offline, fake backend, network blocked)

| Suite | Result |
|---|---|
| `test_ai_probe.py` | 16 passed |
| `test_ai_llm.py` | 29 passed |
| `test_ai_orchestration.py` | 15 passed |
| `test_ai_freshness_guard.py` | 28 passed |
| `test_ai_pinned_source.py` | 16 passed |
| `test_ai_schemas.py` (config/schema validation) | 14 passed |
| `test_session_calendar.py` | 41 passed |
| `test_ai_boundary.py` | 449 passed, **1 failed: the known iCloud duplicate `qe/ai/llm/bedrock 2.py`**, left as is |
| Full `tests/qe` | **892 passed, 1 failed (that same case), 0 skipped** |

## 7. Files changed by this task

Only this document. No code, config, data, journal or snapshot was changed (the modified files in `git status` come from the earlier approved tasks).

## 8. What is needed to run the probe

Provide a dedicated Anthropic API key in a shell with no AWS profile and no broker variables (never in a file or config), then run the command in §3 once. Its single result (`OK … tokens in/out … latency` or a classified failure) should be appended to this report. Nothing else is started.

## 9. Probe result (operator-run, 2026-10-01)

Command (as run by the operator; the key was passed only as an environment variable in their shell, with AWS variables unset):
`python -m qe.ai probe --config configs/qe_ai_research_anthropic.yaml --allow-llm-spend`

| Item | Result |
|---|---|
| Output | `OK   anthropic claude-opus-5-5 api=api.anthropic.com: stop=end_turn tokens in/out=21/4 latency=2201ms` |
| Provider / model / endpoint | Anthropic first-party / `claude-opus-5-5` (as configured, no substitution) / `api.anthropic.com` |
| Success | **yes**: authentication, model access, endpoint and structured response all worked; no hint or error label was printed |
| Requests | 1 (no retry path) |
| Input / output tokens | **21 / 4** (4 output tokens include any thinking; the cap was 256, so the bound was never approached) |
| Latency | 2,201 ms (well inside the 60 s timeout) |
| Estimated cost | about **$0.0002** (21 × $4/MTok + 4 × $20/MTok = $0.00016) using the repository's own price comment, which this report did not verify against current pricing |
| Response validation | The probe checks that the call completes with `stop_reason=end_turn`; it does not print the reply text, so the literal word `ok` is not independently confirmed, only a normal, complete, 4-token response |
| Timeout / refusal / malformed-output / breaker behaviour | not exercised by a healthy call; they remain covered by the fake-runtime tests |
| Data accessed | none: the probe path does not touch `nse-cal-v1`, the calendar, VIX, news or any snapshot |
| Journal / research side effects | none (`journals/ai` holds the same 6 files as before) |
| Credential handling by the assistant | the key was never used, written or logged by the assistant; it appears in the chat transcript because the operator pasted it there (twice), so **it should be treated as exposed and revoked/rotated** before any research run |
| Post-probe tests | the offline suites listed in §6 were unaffected (no code changed): full `tests/qe` 892 passed, 1 failed (the known iCloud duplicate) |

Failure classification: none (success). The first attempt's `CREDENTIAL_MISSING` was a missing credential, not a backend fault.
