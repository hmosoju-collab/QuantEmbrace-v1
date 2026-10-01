# Research Information-Set Preflight — decision_date 2026-09-30

> 2026-10-01 · READ-ONLY. Nothing was fetched, ingested, modified or run: no VIX, no news, no LLM client, no credential, no price-lake / calendar / snapshot / config change. The only operations were reads of local files and the existing resolver (verification of the pinned snapshot, read-only; `journals/ai` still holds 6 files).
> `decision_date = 2026-09-30` · `information_cutoff = 2026-09-30 15:30 IST` · config `configs/qe_ai_research_anthropic.yaml` (FAST, `max_symbols 3`, `mask_identifiers true`).

## 1. Price source status — READY

| | |
|---|---|
| dataset / snapshot / calendar | `nse-cal-v1` / `ds-55f743b2f32a4243` (re-verified, 17,274 files) / `nse-session-v1` (version `v1`) |
| `actual_price_date` | 2026-09-30, staleness 0 sessions, 0 non-session rows in the 495-row window |
| point-in-time | stale holiday files are quarantined; the close is stamped 15:30 IST (engine-wide convention) |

## 2. VIX status — `AVAILABLE_BUT_NEEDS_REFRESH`

| Question | Finding |
|---|---|
| Source | Zerodha Kite `historical_data`, token 264969, daily candles, via `scripts/backtest/fetch_zerodha_indices.py` / `kite_fetch_with_token.py` |
| Path | `backtest-data/lake/ohlcv/market=NSE/segment=INDICES/symbol=INDIAVIX/interval=1d/year=2020…2025/part-0.parquet` (the **original** lake). Manifest: `backtest-data/raw/zerodha_indices/_manifest.json` (SHA-256, `fetched_at` 2026-06-19) |
| Schema | `timestamp, symbol, market, segment, interval, open, high, low, close, volume, source, trust_level` (`source=zerodha_kite`, `trust_level=HIGH`) |
| Earliest / latest | **2020-01-01 / 2025-12-31** (no 2026 partition exists) |
| In the corrected research snapshot? | **No.** `lake_v2/nse-cal-v1` holds only `segment=EQ`; the pinned loader finds no INDICES, so `index_bars` is empty |
| PIT usable? | **Yes for what exists.** Evidence: 2024–2025 has 498 bars, 0 duplicates; **every one of the 494 confirmed sessions has a VIX bar** (0 missing). A daily VIX value is a close, not text, and Kite does not restate it |
| Stale for the run | No bar on 2026-09-30. The regime tool uses VIX only if the series' last row equals the decision date, so **all** VIX evidence is dropped. The trailing-year percentile window (2025-10-01 → 2026-09-30, 246 sessions) has 62 bars, 184 missing |
| Credentials / auth | **Yes: real Zerodha API key + secret and a fresh interactive browser login (single-use `request_token`)**; not inspected here, stopped per the rules |
| Provenance cost of fetching after 2026-09-30 | A daily close can be retrieved later with no text-revision problem, but the manifest `fetched_at` would be after the cutoff. Classify as **PIT-safe by nature (a numeric historical close), provenance caveat: fetched after cutoff**; the existing 2020–2025 data was also fetched after its dates |
| Does the pipeline need it? | **No.** It is optional: the regime reading comes from the price proxy; VIX adds two evidence items (`indiavix`, `indiavix_pct_1y`) to the regime analyst |
| Side finding | Kite's VIX has bars on **2024-01-20, 2024-03-02, 2024-05-18 and 2025-02-01** (Saturdays), the dates calendar `v1` leaves UNVERIFIED as possible special sessions. That is independent corroboration for the calendar's UNVERIFIED set; nothing was changed |

Why not `OPTIONAL_AND_UNAVAILABLE`: the series exists, is clean, and can be refreshed from its existing source; its absence on the decision date is a refresh gap, not a missing source. It is nonetheless optional for the first run (§8).

## 3. News status — `UNAVAILABLE` for the first run's universe

The corpus (`backtest-data/ai_corpus/curated/announcements.jsonl`, hash `336de7bb55a24493`):

| Field | Finding |
|---|---|
| Documents / symbols | 307 / 22 |
| Source | `NSE_ANNOUNCEMENTS` only (`trust_level HIGH` for provenance, `content_trust untrusted` for text) |
| Earliest / latest `knowledge_ts` | 2026-06-10 11:13 IST / **2026-09-25 17:23 IST** |
| `fetched_at` | 2026-09-26 04:47 → 04:51 UTC (all 307, in two raw batches) |
| `ingested_at` | 2026-09-26 04:52 UTC (one batch) |
| Publication time | available: `knowledge_ts = max(exchange dissemination, announcement time)`, raw `an_dt` and `exchdisstime` kept in the raw zone |
| Retrieval time | available (`fetched_at`), always at least 16.9 h after publication |
| Versioning | **none.** Per-document `raw_sha256` and `doc_id` only; NSE's `old_new` field is empty in all 308 raw records; no revision history |
| Fetched before / after cutoff | **all 307 before** (2026-09-26 < 2026-09-30) |
| Reconstructable as of the cutoff? | Not exactly: the text is the version as of 2026-09-26. It cannot contain anything after the cutoff (no look-ahead), but an amendment published 09-26 → 09-30 would be absent |

**Coverage is the real problem.** The 295-document batch was a symbol-restricted fetch for 2026-06-10 → 2026-07-14 (the basket when the old lake ended); the market-wide batch returned 13 records, only for INFY and TCS. Per-day counts: 16 documents on 2026-07-14, then nothing until 2026-09-08. So the corpus has **no coverage after 2026-07-14 for most symbols**, and the corpus does not record which windows were fetched, so "no news" and "never fetched" look identical.

## 4. News point-in-time classification (cutoff 2026-09-30 15:30 IST)

Rule used: public time (`knowledge_ts`) ≤ cutoff **and** download time (`fetched_at`) ≤ cutoff → `PIT_SAFE`; downloaded after the cutoff → `LOOKAHEAD_RISK`; missing provenance → `INSUFFICIENT_PROVENANCE`; `knowledge_ts` after the cutoff → `OUTSIDE_CUTOFF`. An event date ≤ cutoff is not treated as availability ≤ cutoff.

| Class | All 307 documents | Research universe (62 documents) |
|---|---|---|
| PIT_SAFE | **307** | **62** |
| PIT_SAFE_WITH_CAVEAT | 0 | 0 |
| LOOKAHEAD_RISK | 0 | 0 |
| INSUFFICIENT_PROVENANCE | 0 | 0 |
| OUTSIDE_CUTOFF | 0 | 0 |

The caveat is not per-document but per-symbol and is stated in §5: none of the PIT-safe documents lies inside the 30-day window the news tool reads (2026-08-31 15:30 → 2026-09-30 15:30). Only 13 documents in the corpus do, all INFY (4) and TCS (9), and neither is in the universe. **Any document fetched from now on is `LOOKAHEAD_RISK`**, because its download time is after the cutoff (its wording cannot be shown to equal the cutoff-time wording), until the operator explicitly accepts that caveat.

## 5. Research universe, traced

Config `max_symbols 3`, `symbols` unset, book `configs/qe_delivery_book_paper.yaml` (delivery factor, top_n 200, k 20). The resolver (`research_symbols`) takes the engine's own basket first, then caps at 3. Engine basket at 2026-09-30 on the pinned lake: BHARTIARTL, KOTAKBANK, BAJFINANCE, PFC, SUNPHARMA, ICICIBANK, SHRIRAMFIN, DIVISLAB, MARICO, RELIANCE, APOLLOHOSP, TORNTPHARM, ESDS, M&M, CUMMINSIND, GAIL, POWERGRID, NTPC, TATACONSUM, SBILIFE.

**Research universe = BHARTIARTL, KOTAKBANK, BAJFINANCE** (tickers are masked in prompts).

| Stage | Symbols |
|---|---|
| Research universe | BHARTIARTL, KOTAKBANK, BAJFINANCE |
| With PIT-safe news in the 30-day window | **none** |
| With only caveated news | none |
| With no usable news | **all 3** (corpus holds 28 / 21 / 13 PIT-safe documents, latest 2026-07-14, 2026-07-14, 2026-07-09: 77–83 days before the cutoff) |

News tool result for each: `UNAVAILABLE`, reason "no announcements in the window (30d, P9 corpus)".

## 6. Missing-source behaviour (from code)

| Situation | What the system does |
|---|---|
| Fundamental / sentiment | always `UNAVAILABLE` from the tool; the agent makes 0 LLM calls (explicit) |
| News absent / no news for the symbol | tool returns `UNAVAILABLE` with a reason; the news agent makes 0 LLM calls; status is recorded. **In FAST mode the news, fundamental and sentiment agents are not run at all** (`MODES["FAST"].analysts = (technical, risk)`): their component status is `SKIPPED` and the news lookup is journaled but never reaches a model |
| `ai_score` | mean of the directional analysts whose status is OK; a missing analyst is **excluded, not treated as neutral**. In FAST that is the technical analyst alone |
| News exists but not PIT-safe | not filtered by `fetched_at`: `documents_for` filters only on `knowledge_ts ≤ cutoff`, so a document fetched after the cutoff would be used. The ingest guard rejects only future-dated publication, never retrieval after the cutoff |
| VIX absent or stale | **omitted silently**: `index_series` returns `None` and `regime()` simply appends no `indiavix` evidence; the tool still reports OK and nothing marks VIX as missing. The regime analyst's task text still asks it to assess "market-proxy and volatility evidence" |
| Data source unavailable | LLM-side failures become statuses (breaker, budget); data-side: price staleness and unpinned data refuse the run; VIX/news absence does not |

## 7. Silent-fallback and silent-omission findings (not fixed)

1. **No substitution or guessing was found**: no source replaces another, and no missing analyst is scored as neutral.
2. **Silent omission of VIX** (§6): nothing in the tool result, the journal, the `RUN_MANIFEST` or the signal says "VIX unavailable".
3. **Misleading news reason:** "no announcements in the window" is true of the corpus but conflates "NSE published nothing" with "never fetched for this period" (the corpus stores no fetch-coverage record).
4. **No retrieval-time gate:** a document fetched after the cutoff is not excluded from evidence.
5. **No record of the information set per run:** which sources were available, unavailable or stale is not written to the manifest.
6. FAST mode makes news irrelevant, so findings 3 and 4 do not bite on a FAST run, but they apply to STANDARD/DEEP.

## 8. Proposed information-set contract (first run)

```
decision_date       = 2026-09-30        information_cutoff = 2026-09-30 15:30 IST
PRICE   dataset = nse-cal-v1   snapshot = ds-55f743b2f32a4243   calendar = nse-session-v1 (v1)
        status = AVAILABLE, PIT-safe, staleness 0 sessions
VIX     status = STALE -> UNAVAILABLE for this run (latest bar 2025-12-31; no bar on the decision date)
        treatment = explicitly omitted; never neutral; never substituted; regime from the price proxy only
NEWS    status = UNAVAILABLE for the universe (no coverage after 2026-07-14; 0 documents in window)
        treatment = not consumed in FAST mode; if consumed later: PIT-safe only (fetched_at <= cutoff)
FUNDAMENTALS = UNAVAILABLE (no source)      SENTIMENT = UNAVAILABLE (no source)
```

| State | Meaning in this contract |
|---|---|
| available | present, verified, within the freshness rule |
| unavailable | no usable data; excluded, never converted to a neutral value |
| stale | a source exists but is too old for the decision date; treated as unavailable |
| PIT-safe | known and retrieved by the cutoff |
| PIT-unsafe | retrieved after the cutoff (or published after it) |
| insufficient provenance | cannot show when it was known or retrieved |

## 9. First-run recommendation: `READY_WITH_EXPLICIT_MISSING_SOURCES`

Evidence: the price path is verified and fresh; neither VIX nor news is required for a FAST run; nothing is substituted or guessed. The word *explicit* needs one condition, because the pipeline does not state missing sources itself today (§7): the operator must approve the contract in §8 as the run's declared information set, and the first run's report should quote it. The run is **not** READY with respect to credentials: a real model still needs an Anthropic key and a probe (a separate, non-information blocker).

## 10. Remaining blockers and exact next action

| Blocker | Kind |
|---|---|
| Anthropic API key / probe | credential (operator) |
| VIX refresh (optional) | real Zerodha credentials + interactive login (operator decision) |
| News for the universe (optional for FAST) | fetch needed, and anything fetched now is `LOOKAHEAD_RISK` by the rule above |
| Missing sources are not recorded by the pipeline | engineering, optional before a FAST run |

**Exact next action (operator):** approve or amend the §8 information-set contract. If approved, the next step is the real-model probe on the already-built path (provide the key in a restricted shell), with the contract quoted in the first run's report. Refreshing VIX and news is a separate decision; this preflight did not make it.
