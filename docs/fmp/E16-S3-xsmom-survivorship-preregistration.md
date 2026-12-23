# E16-S3 — Pre-registration: US cross-sectional momentum (XSMOM) survivorship rerun

Written 2026-12-22, before any data for this test exists and before any result. Story E16-S3 (docs/fmp/14). Approved as a story by the operator on 2026-12-22. This document is the test's contract: once the run starts, nothing in sections 3 to 9 changes.

Status: **PRE-REGISTERED, NOT RUN. BLOCKED** on two dependencies (section 2). No script for this test exists yet; the runner named in section 10 is `[PLANNED — not yet implemented]`.

## 1. The original result and the condition it carries

Source: ADR-041 Phase 2 screen, report `docs/strategy/us-qc-candidate-report.md` (2026-07-10), harness `scripts/backtest/run_us_rotation_study.py`, results `reports/us_screen/screen_20260710_171611_cost5bps.json` and `…171715_cost10bps.json`, data snapshot `ds-b9b110ac58d57cae`.

| Measure (5 bps, window 2006-06-30 → 2026-07-09) | XSMOM | SPY buy-hold |
|---|---|---|
| Net excess Sharpe (vs SHY) | 0.86 | 0.54 |
| CAGR | 23.0% | 11.32% |
| Max drawdown | −49.0% | −55.2% |
| Positive years | 15/19 | 16/19 |
| Sharpe at lookback ×0.75 / ×1.25 | 0.81 / 0.78 | — |
| Sharpe at 10 bps | 0.85 | — |

Verdict at the time: PASS on all five gates, flagged ⚠️. The report states that the universe was **today's 74 mega-caps** (`backtest-data/reference/us_universe.json`, `type == "stock"`), chosen because they won, so the 23% CAGR is survivorship-inflated. Its condition, verbatim in substance: *XSMOM is conditionally shortlisted; before any qe port it must be re-tested on a survivorship-free universe. If the survivorship-free Sharpe collapses below G1, XSMOM dies here and is recorded like every other falsified hypothesis.* The planned route was QuantConnect's free cloud tier; it was never run (open since Phase 2, `memory/open_tasks.md`, `docs/strategy/us-qe-phase4-report.md`). E16-S3 runs the same falsification on FMP data instead. The condition is unchanged.

## 2. Dependencies (the test cannot start before both hold)

| Dependency | What it provides | State on 2026-12-22 |
|---|---|---|
| E15-S3 | Point-in-time S&P 500 membership including members later removed or delisted (`services/backtesting/us_universe.py` over pinned builds of `lake/reference/index_membership` and `lake/reference/instruments`) | Being written; not reviewed; no membership build promoted |
| E10-S1 | US daily prices in the new root `lake_v2/us-fmp-v1/ohlcv`, built only if its own gate passes | Not started; no FMP price data in the lake |

If E10-S1's gate fails, this test is **BLOCKED**, not run on other data. It is never run on unvetted prices, on the Yahoo-sourced lake for some names and FMP for others, or on the QC cloud as a quiet substitute. A different data route would need a new pre-registration.

## 3. Hypothesis

- **H0 (the survivorship explanation).** The original pass came from selecting today's winners. On a universe that an investor could have known at each rebalance date, including names that later fell out of the index or were delisted, the same rule does not clear the original gate.
- **H1 (a real effect).** The same rule, unchanged, clears all five original gates on the point-in-time universe.

## 4. The strategy, copied from the original screen

Every element is the original harness's code path (`run_us_rotation_study.py`): `w_xsmom`, `_mom`, `month_ends`, `run_weights`, `metrics`, `evaluate_gates`. The runner imports these functions; it does not copy or edit them.

| Element | Definition |
|---|---|
| Signal | Momentum `(L)-1`: total return from the month-end 12 months before the last completed month-end to the last completed month-end (`_mom(px, t, L-1, skip_last=1)`), L = 12 |
| Selection | Top 10 by that momentum among eligible names; equal weight 1/10 each. If fewer than 30 eligible names have a momentum value, no target that month (the existing guard) |
| Rebalance | Signal at each month-end close T. Trade at the close of T+1. New weights earn returns from T+2. Weights drift with returns between rebalances |
| Prices | Total-return (dividend-adjusted) daily closes |
| Costs | One-way turnover × 5 bps at execution (turnover = ½ Σ|Δw|, charged ×2). 10 bps rerun as sensitivity |
| Cash proxy | SHY daily total return |
| Lookback perturbations | L = 9 and L = 15 (±25%) |

**The one change**, and the subject of the test: the eligible set at signal date T is no longer a fixed list. It is the set of point-in-time members on T (section 5), passed to `w_xsmom` in place of the fixed `megacaps` list at each T.

A held name that leaves the index stays held until the next rebalance, as in the original engine. A held name whose price series ends (delisting) earns 0 from its last bar onward in the primary run: that is what the original engine does with a missing return (`NaN → 0.0`, as if sold at the last close). Section 7 adds a harsher delisting sensitivity.

## 5. Universe

Two universes, both built from E15-S3's point-in-time S&P 500 membership, with members that were later removed or delisted included:

| | Definition | Role |
|---|---|---|
| **U-A (primary)** | Every S&P 500 member on signal date T (`USUniverse.members(T)`, `include_unknown_start=True`, `follow_renames=True`) | Decides the verdict |
| **U-B (size-matched)** | The 74 members of U-A with the highest median daily dollar volume (unadjusted close × volume) over the 63 sessions ending at T | Isolates survivorship from the change in universe size: the original list also had 74 names |

How a member is priced: through the `instrument_id` E15-S3 resolved, mapped to the price root's symbol. A member with no `instrument_id` is priced by its raw ticker only when the instrument master shows that ticker was not used by another company during the member's spell; otherwise it is counted as **not covered**. Nothing is guessed and no name is compared.

## 6. Coverage: when the answer is INCONCLUSIVE

A survivorship test run on price data that is itself missing the dead companies proves nothing. FMP's delisted list is known to be thin before 2020 (docs/fmp/05 section 10). Coverage is therefore measured before any return is computed, and reported whatever the verdict.

Definitions, over the primary window, at each month-end T:

- a **member-month** is one U-A member on one T;
- it is **covered** if the price root has a total-return close for that member on T (or within the 5 sessions before T) and, for a member that leaves the index or stops trading before T+1 month, bars until its last trading day or its index exit, whichever is first.

Pre-declared thresholds. The verdict is **INCONCLUSIVE** if any of these fails:

| Measure | Threshold |
|---|---|
| Covered share of all member-months | ≥ 95% |
| Covered share of member-months in each calendar year | ≥ 90% |
| Covered share of member-months of members that **left** the index during the window (the names survivorship removes) | ≥ 90% |
| Months with no target because fewer than 30 names had a momentum value | 0 |

The report also gives, per year: members, covered members, members with unknown start dates, members found through a rename, and uncovered members listed by raw ticker. An INCONCLUSIVE result leaves XSMOM's status exactly where it is (CONDITIONAL) and names the missing data.

## 7. Period, metrics and sensitivities

| Item | Pre-registered value |
|---|---|
| Primary window | 2006-06-30 → 2026-07-09, identical to the original. Signals need 13 month-ends of prices before the first trade |
| Extended window | 2006-06-30 → latest bar in the root: reported, no weight in the verdict |
| Metrics | The original `metrics()`: CAGR, annualised volatility, net excess Sharpe vs SHY (252 days), max drawdown, positive calendar years (years with ≥ 210 sessions), worst year, final NAV multiple |
| Benchmarks | SPY buy-hold and 60/40 SPY/IEF on the same price root |
| Data sanity, hard abort | SPY total return 2023 / 2024 / 2025 within 0.5 pp of 26.18 / 24.89 / 17.72% (the original anchors) |
| Sensitivities, reported | 10 bps costs; the extended window |
| Delisting sensitivity S-DL | A held position whose price series ends before the next rebalance takes −30% on the session after its last bar |
| Diagnostic D-ORIG, no weight | The original 74-name list on the FMP price root over the primary window, to separate the price-source effect from the universe effect |

## 8. Decision rule

The original gate is applied **unchanged and not relaxed**: G1 net excess Sharpe ≥ 0.80 · G2 ≥ 70% positive years · G3 max drawdown no worse than SPY's · G4 Sharpe above SPY's · G5 both lookback perturbations ≥ 0.60.

| Outcome | Condition | Meaning |
|---|---|---|
| **INCONCLUSIVE** | Any coverage threshold in section 6 fails | Nothing is concluded; XSMOM stays CONDITIONAL |
| **FALSIFIED** | U-A fails any of G1–G5 | The original conclusion does not hold on a survivorship-free universe. XSMOM is not shortlist-eligible and is recorded with the falsified hypotheses. If G1 is the failing gate, the survivorship explanation is confirmed in the report's words |
| **FRAGILE** (treated as falsified) | U-A passes all five, but U-B fails any of G1–G5, or U-A's G1 Sharpe under S-DL is below 0.80 | The pass depends on universe size or on optimistic treatment of delistings. Not shortlist-eligible. Not rerun with different settings |
| **SURVIVES** | U-A and U-B pass all five, and U-A's G1 Sharpe under S-DL is ≥ 0.80 | The condition from Phase 2 is met. XSMOM becomes shortlist-eligible on the footing RPLITE had after Phase 2. That allows the next gated steps (LEAN cross-check, qe port, walk-forward, US Forward Gate pre-registration), each with its own approval. It does not allow paper or live trading |

A result between categories does not exist: the rows are checked top to bottom and the first that applies is the verdict.

## 9. Rules for the run

- One run of the primary specification. Parameters, universes, thresholds and the window are not changed after any output is seen.
- A defect found after the run may be fixed only if it is in data handling or plumbing, not in the strategy, universe or gate definitions. The defect, the fix and both results are reported.
- Inputs are pinned: the membership build, the instruments build, the symbol-changes build and the price-root snapshot ids, the code commit, and the SHA-256 of this document are written into the result file before the first return is computed.
- No result of this test changes paper or live behaviour. Backtesting recommends; a person decides.

## 10. Outputs

| Output | Path |
|---|---|
| Runner | `scripts/backtest/run_xsmom_survivorship_rerun.py` `[PLANNED — not yet implemented]` |
| Result file (JSON: coverage, every metric, every gate, verdict, pinned ids) | `reports/us_screen/xsmom_survivorship_<timestamp>.json` |
| Report (coverage tables, results, verdict in the terms of section 8) | `docs/fmp/evidence/E16-S3-xsmom-survivorship-result.md` |
| Status updates after the operator reviews it | `docs/strategy/us-qc-candidate-report.md` (XSMOM row), `memory/open_tasks.md` |
