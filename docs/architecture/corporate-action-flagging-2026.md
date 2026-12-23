# Corporate-Action Detection and Flagging (2026-10-01)

> Implements review finding #2 of the first real FAST run ([first-real-fast-research-run-2026-09-30.md](first-real-fast-research-run-2026-09-30.md) §K): the price lakes hold **raw** Bhavcopy closes, so a split or bonus is a one-day crash. **Flagging only: prices are never adjusted.** No LLM call, no credentials, no data download, no change to the lake, calendar, snapshot or any trading component.

## 1. Problem

KOTAKBANK fell 80% on 2026-01-14 (close 421.0 against 2,132.6) and BAJFINANCE 90% on 2025-06-16. Every return, drawdown and moving-average window that spans such a row mixes two price bases. In the first real run, KOTAKBANK's `ret_252d` (−79%), `dd_252d`, `sma200_gap` and `risk.max_dd_252d` were artifacts; the model suspected it but still scored the name. The same distortion also dragged the equal-weight regime proxy on every split day of a member.

## 2. Detection (`qe/ai/tools/corporate_actions.py`, detector `ca_detect/1`)

From the price data itself, for each symbol on consecutive session rows:
- a candidate is a one-day close ratio ≤ 0.75 or ≥ 1.35 that **snaps within 2.5%** to a clean ratio (1/2, 1/3, 2/3, 1/4, 1/5, 1/6, 1/8, 1/10, 1/20 and their inverses);
- the move must be idiosyncratic: the cross-sectional median |move| that day is under 5% (a market-wide crash is not a split);
- **HIGH** confidence when traded volume corroborates (volume against the prior 20-row median is at least 70% of the share-count change), otherwise **MEDIUM**.

It is deliberately conservative: a false positive only causes a metric to be omitted. A first version corroborated too loosely (for a 1:2 split "at least half of ×2" is just normal volume); a test exposed it and the threshold was tightened before the ledger was committed.

## 3. Ledger `v1` (`governance/corporate_actions/nse-ca-v1.json`)

Immutable (written once, never overwritten), digest-checked on every load, and bound to the snapshot it was detected on.

| | |
|---|---|
| Source | pinned corrected lake `nse-cal-v1`, snapshot `ds-55f743b2f32a4243` (re-verified first), calendar `v1`; 1,729 sessions × 3,437 symbols |
| Digest | `f2cef1499d9b5e84…` |
| Actions | **249**: 201 HIGH, 48 MEDIUM; 228 split/bonus, 21 consolidation; by year 2019 16 · 2020 40 · 2021 23 · 2022 32 · 2023 24 · 2024 45 · 2025 42 · 2026 27 |
| Known events | KOTAKBANK 2026-01-14 ×0.197 (snaps to 1/5, volume ×5.18, HIGH); BAJFINANCE 2025-06-16 ×0.1005 (1/10, volume ×9.25, HIGH); BHARTIARTL none |
| Limits stated in the file | `authoritative_actions_feed_consulted: false`; detected from raw closes |

Many MEDIUM entries are illiquid names oscillating between clean ratios or ETF unit changes; they omit a metric and are harmless.

## 4. How research uses it

Pinned by the existing data-source mechanism: `data_source.corporate_actions: v1` in `configs/qe_ai_research_anthropic.yaml` and `…_bedrock.yaml` (the new field is optional and excluded from the hash when unset). On load the ledger must exist, pass its digest check **and have been detected on exactly the pinned snapshot**; otherwise the run is refused (no skip, no fallback).

| Tool | Behaviour when a look-back crosses an action (ex-date strictly after the window's first row) |
|---|---|
| `technical` | omits `ret_n`, `smaN_gap`, `rsi14`, `vol_63d`, `dd_252d` for the windows that span it; keeps every unaffected metric; adds `tech.corp_action` evidence naming the action and the omitted metrics |
| `risk` / `risk_metrics` | omits `vol_63d` / `max_dd_252d` the same way; adds `risk.corp_action`. Fusion's optional hard caps see `None` for an omitted metric, so they do not trigger on an artifact |
| `regime` | masks the split-day return of the affected member out of the equal-weight proxy and adds `regime.actions_masked` |
| manifest | `RUN_MANIFEST.information_set.corporate_actions`: `AVAILABLE` (ledger version, digest, source snapshot, per-symbol actions in the 252-row window) or `NOT_PINNED` with the warning that raw-price artifacts are possible |

`TOOLS_VERSION` is now `qe_ai_tools/3` (the evidence contract changed). A window that starts on the ex-date itself is single-basis and is not omitted. Nothing is adjusted, so no synthetic price ever reaches a model.

**Effect on the 2026-09-30 universe (offline preview, no model call):** BHARTIARTL 9 technical items, no action; BAJFINANCE 9 items, no action in any window; **KOTAKBANK 7 items, `tech.corp_action` = "ex 2026-01-14 x0.197412 HIGH | omitted: ret_252d,sma200_gap,dd_252d"** and `risk.corp_action` replacing `risk.max_dd_252d`; the regime proxy masks 2 split-day returns (proxy vs SMA200 moves from 0.0813 to 0.0833). The research-config hash of the real anthropic config changed (`23fda557a65f` → `52934b421490`) because of the new pin; no shadow gate binds to it.

## 5. Not done / limits

- **The first real run was not repeated** (no key in the assistant session); its KOTAKBANK signal remains the artifact-based one and is superseded only by a new run.
- No authoritative corporate-actions feed exists; ratios that are not clean (for example a 3:7 rights adjustment) and events hidden inside a data gap are not detected (false negatives), and a real crash that happens to land on a clean ratio with a volume spike would be flagged (a false positive that only omits metrics).
- Prices, the engine's own momentum/vol logic and the delivery factor are unchanged; the engine is not touched. `quant` evidence (delivery factor) and the liquidity universe (close × volume turnover) are not price-basis sensitive.
- The ledger is not wired into `run_shadow`/`post_trade` (not on the research path).

## 6. Tests and files

New `tests/qe/ai/test_ai_corporate_actions.py`, **20 tests**: detection (HIGH, MEDIUM, consolidation, ordinary and non-clean moves, market-wide crash guard, multiple events), ledger (roundtrip, digest, immutability, snapshot/version binding, loader refusals for missing / wrong snapshot / tampered), spanning boundary, tool omission and declaration, unaffected symbol, no-ledger behaviour unchanged, risk and regime, manifest declaration, pinned run and refusal, hash stability, the committed ledger and configs. Mutation checks (boundary, no omission, loose volume rule) each fail a test. Full `tests/qe`: **929 passed, 1 failed** (the known iCloud duplicate `bedrock 2.py`, untouched); ruff clean; the AI import boundary was not modified.

Files: `qe/ai/tools/corporate_actions.py` (new), `qe/ai/tools/{pit,datasource,market_data,risk,regime}.py`, `qe/ai/config.py`, `qe/ai/orchestration/{graph,information_set}.py`, `qe/ai/fusion/view.py`, `scripts/backtest/detect_corporate_actions.py` (new), `governance/corporate_actions/nse-ca-v1.json` (new), the two real-backend configs, `tests/qe/ai/test_ai_corporate_actions.py` (new), this document.
