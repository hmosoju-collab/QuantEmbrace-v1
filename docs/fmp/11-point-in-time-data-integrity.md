# 11 — Point-in-Time Data Integrity

Status: APPROVED by the operator 2026-12-21. Not built.

## 1. The rule

A backtest on date D may use a fact only if the fact was public before D's decision time. The period a fact describes is not when it became known.

## 2. The six kinds of time

| Name | Column | Meaning | Example |
|---|---|---|---|
| Event date | `ex_date`, bar `timestamp` | When something took effect in the market | Split ex-date |
| Fiscal period | `fiscal_year`, `fiscal_period`, `period_end` | The period a statement describes | Quarter ended 2026-09-30 |
| Publication date | `filing_date`, `accepted_at`, `announcement_date` | When the source made it public | Results filed 2026-11-03 |
| Provider update date | provider's own field, when given | When the provider last changed the record | ETF holdings `updatedAt` |
| Retrieval date | `retrieved_at`, `first_seen_at` | When our ingestion obtained it, and first obtained it | Our pull on 2026-12-21 |
| Effective date | `available_at`, `effective_from` | The date our loaders treat the fact as usable | Publication date plus one session |

`available_at` is always derived by a written rule and always carries `available_at_quality`. It is never copied from `period_end`.

## 3. What FMP gives us

| Question | Finding | Evidence |
|---|---|---|
| Publication dates on US statements | Present for modern periods. On the oldest 10–26% of rows the filing date equals the period end | Probe, section 5 of doc 05 |
| Publication dates on Indian statements | Absent. Filing date equals period end on 95–100% of rows, including in the bulk file | Same |
| Time zone of `acceptedDate` | Not stated. An FMP article says US Eastern is an inference | Docs |
| Historical revisions or point-in-time snapshots | No such endpoint found. FMP's own material says standard statements may be replaced by restated values | Docs |
| As-reported statements | US from 2009; none for India | Probe |
| Delisted companies | US yes; India present but depth unknown | Probe |
| Historical index constituents | S&P 500 from 1957 (Nasdaq and Dow documented, not probed); nothing for NIFTY | Probe |

Conclusion: FMP is not a point-in-time database. Point-in-time behaviour has to be built on our side.

## 4. `available_at` rules

| Quality | Rule | Applies to | Backtest-eligible by default |
|---|---|---|---|
| `FILED` | Next exchange session after `filing_date`. `accepted_at` is recorded but its time of day is not trusted until its time zone is confirmed | US rows where filing date is later than period end | Yes |
| `ANNOUNCED` | Next NSE session after the results announcement date from NSE corporate announcements | Indian rows that can be joined to an announcement | Yes, once the announcement dataset is validated |
| `FIRST_SEEN` | Next session after `first_seen_at`, for periods whose `first_seen_at` is within a plausible reporting window after period end | Periods captured going forward by our own ingestion | Yes |
| `ESTIMATED` | Period end plus a fixed conservative lag (proposal: 60 days quarterly, 90 days annual; to be set per market in the story) | Rows with no publication date | No. Opt-in per study, and the study report must say so |
| `NONE` | No date | Anything else | No |

Loaders refuse rows that are not eligible unless the study config opts in explicitly, and the run journal records the opt-in.

## 5. Capture strategy for revisions

FMP gives one current view. We keep our own history of that view.

1. Every pull is saved verbatim and never overwritten.
2. On curation, each (instrument, statement, period) gets a `values_hash`.
3. If a later pull has a different hash for the same period, a new row is written with `revision` incremented and its own `first_seen_at`. The old row stays.
4. The point-in-time loader returns, for date D, the highest revision whose `available_at` is on or before D.
5. A scheduled re-pull of a fixed sample (starting with the probe's RELIANCE and AAPL statements, due about 2027-01-20) measures how often FMP changes history. The result decides how much weight to put on step 3 for old periods.

Limit, stated plainly: revisions that happened before our first pull are invisible. For US data the as-reported endpoint narrows that gap from 2009; for India nothing does.

## 6. Controls by bias

| Bias | Control | Where enforced |
|---|---|---|
| Look-ahead in fundamentals | `available_at` rules; ineligible rows refused | Fundamentals loader |
| Look-ahead in corporate actions | Adjustment computed as of the query date from `ex_date`; future actions never adjust past bars | Existing read-time adjustment; unchanged |
| Look-ahead in classification | Sector and industry are current-only; `classification_asof` is stored; loaders refuse to use them before that date unless opted in | Instrument master loader |
| Survivorship | US universes built from index membership history and delisted listings. Indian universes built from the lake's own symbol history, which already contains names no longer listed | Universe loader |
| Wrong adjusted prices | FMP prices never replace NSE prices. Adjusted series are derived from unadjusted prices plus actions. A promoted US price root passes the rounding and agreement gate | Promotion gate |
| Duplicates | Curated tables have declared keys; duplicates fail the build | Validator |
| Symbol mapping errors | Joins use `instrument_id` with validity dates. Unmapped symbols are counted and reported, never silently dropped or guessed | Instrument master build |
| Corporate-action errors | Two sources where possible; disagreements listed; a new ledger version is a human decision | Reconciliation report |
| Reporting-date errors | Quality tier on every row; filing date equal to period end is never `FILED` | Curation |
| Restatements | Section 5 | Curation and loader |
| Currency | Reported currency kept per row; no stored conversion; a study that mixes currencies must name its FX series and its `available_at` | Loader |
| Calendar errors | Promoted price rows are checked against the session calendar for their exchange; bars on confirmed non-sessions are rejected and reported | Validator |

## 7. Things FMP cannot be assumed to provide

- Complete delisted Indian equity history.
- NIFTY index membership history.
- Original (pre-restatement) Indian financials.
- Historical sector classification for any market.
- Demergers and rights issues as events.

Each is listed as a gap in doc 06 with a suggested source.

## 8. Acceptance criteria

- A test builds a synthetic statement history with a late filing and a restatement, and shows the loader returns the right version on each date.
- No row has `available_at` earlier than or equal to `period_end`.
- A study that reads `ESTIMATED` or `NONE` rows without the opt-in fails at load.
- The 30-day re-pull comparison is run and its result recorded.
