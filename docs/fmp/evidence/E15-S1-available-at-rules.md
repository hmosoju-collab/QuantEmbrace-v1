# E15-S1 — `available_at` rules (and the E15-S2 revision rules they feed)

Status: built 2026-12-22, awaiting review. Code: `services/backtesting/pit.py`. Tests: `tests/backtest/test_pit.py` (24), plus the loader acceptance tests in `tests/backtest/test_fundamentals_loader.py`.

## 1. What `available_at` means

A row may be used from `available_at`. It is always the **open of an exchange session**, stored as a timezone-aware UTC timestamp:

| Market | Session open | In UTC |
|---|---|---|
| US | 09:30 America/New_York | 14:30 (EST) or 13:30 (EDT), same date |
| NSE | 09:15 Asia/Kolkata | 03:45, same date |

It is always the open of the first session **strictly after** a base date. A loader asked "as of date D" uses D's session open as the cutoff, so a row that becomes usable at D's open is visible to a decision taken on D and not to one taken on the day before.

## 2. The rules, in order (first that applies wins)

| Quality | Base date | Conditions | Eligible by default |
|---|---|---|---|
| `FILED` | `filing_date` | US only. `filing_date` > `period_end`, and not later than our retrieval date | Yes |
| `ANNOUNCED` | results-announcement date (NSE, E11-S4) | > `period_end`, not later than our retrieval date | Yes |
| `FIRST_SEEN` | exchange-local date of `first_seen_at` | `period_end` < that date ≤ `period_end` + window | Yes |
| `ESTIMATED` | `period_end` + fixed lag | a period end exists | **No** — opt-in only |
| `NONE` | — | no period end | No (cannot be placed in time) |

Constants (in `pit.py`):

| | US quarter | US annual | NSE quarter | NSE annual |
|---|---|---|---|---|
| ESTIMATED lag (days) | 60 | 90 | 60 | 90 |
| FIRST_SEEN window (days) | 120 | 180 | 120 | 180 |

Why these lags: US 10-Q deadlines are 40–45 days and 10-K 60–90 days; Indian results are due within 45 days of a quarter and 60 days of the year end (SEBI LODR reg. 33). 60/90 is later than every deadline. The FIRST_SEEN window is twice the lag: a period our ingestion first sees within it is a period "captured going forward" (doc 11 §4); a period first seen later (for example a 2013 quarter first pulled in 2026) is not, and falls to ESTIMATED.

Decisions where doc 11 left room:

- **`filing_date` equal to `period_end` is never FILED.** It falls through to FIRST_SEEN or ESTIMATED.
- **A publication date later than our own retrieval is not believed** (it cannot have been public before we saw the row). The row falls through. Doc 05 found future dates in FMP's delisted list; this guards statements against the same.
- **`accepted_at` is stored, never used.** FMP gives no time zone. The curator reads it in the market's zone (US Eastern / IST) only so the column is a valid timestamp. The probe shows why the date-based rule is safe anyway: META FY2025 was accepted "2026-01-28 19:13:46" with filing date 2026-01-29, and IBM Q3 2026 "2026-10-21 18:15:58" with filing date 2026-10-22 — an acceptance after the US close carries the next day as its filing date, so "next session after the filing date" is never earlier than the real publication. The cost is up to one session of delay for filings made before the open.
- **Indian rows are never FILED**, even the 0–5% whose filing date differs from the period end (doc 05 §5).
- **A later revision is floored** at the open of the first session after its own `first_seen_at` (`pit.revision_floor`); when that binds, its quality becomes FIRST_SEEN.

## 3. Sessions

| Market | Rule | Name in curator version |
|---|---|---|
| US | Weekday rule: every Monday–Friday is a session. No US holiday calendar exists in the repository | `weekday` |
| NSE | `governance/calendars/nse-session-v1.json` (coverage 2019-08-23 to 2026-09-30; 2,532 CONFIRMED, 32 UNVERIFIED, 32 UNKNOWN entries). A date the calendar has not CONFIRMED uses the weekday rule | `nse-session-v1:6c8f9f4e99c6` |

Why the weekday rule is safe: it can name a holiday as the "next session", which is earlier than the true next session, but no session lies between the two, so a decision taken on any real session sees the row no earlier than an exact calendar would allow. A weekend special session is skipped, which is later (safe). The stored timestamp can therefore name a holiday's 09:30; that is cosmetic.

The session rule is part of each curator's version string, so a new calendar version gives a new curated build id. Loading the NSE calendar fails closed: if it cannot be read, `curators()` raises.

## 4. The invariant

No derived `available_at` falls on or before `period_end`: every base date is on or after the period end and the result is a session strictly after it. `test_never_on_or_before_period_end_property` checks it over 134 period ends × 2 markets × 2 frequencies × 4 filing dates × 5 first-seen offsets. `pit.available_after_period_end_problem(row)` is the row-level check; the curators apply it to every row before `validate_rows`.

## 5. Requested change to `reference_tables.FUNDAMENTALS` (owned by another agent)

No column, type or schema-version change. Two edits:

1. Enforce the invariant in the table itself (doc 08 §5 "As built" lists it as not enforced yet):

   ```python
   from backtesting.pit import available_after_period_end_problem   # pit.py is standard-library only; no cycle
   ...
   FUNDAMENTALS = TableSpec(
       ...
       rules=(_available_at_rule, _revision_rule, _extra_rule, available_after_period_end_problem),
   )
   ```

2. Comments that say what the stored values mean (E15-S2):

   ```python
   Column("first_seen_at", "timestamp", nullable=False),  # retrieval time of the ingest this build was made from
   Column("revision", "int64", nullable=False),  # 0 in every build: a build is ONE observation; the loader
                                                 # numbers revisions across pinned builds (pit.number_revisions)
   Column("values_hash", "string", nullable=False),  # pit.values_hash: "vh1:" + SHA-256 of the numbers
   ```

   and in doc 08 §5: "`revision` — 0 in a curated build; the point-in-time loader assigns 0, 1, … across the builds it is pinned to, ordered by `first_seen_at`."

## 6. Revisions (E15-S2), in brief

- `values_hash` = `"vh1:"` + SHA-256 of the sorted pairs (name, canonical number) over the set core line items, every number inside `extra` (keys prefixed `x.`), and `reported_currency`. Integral floats encode as integers, so the JSON endpoint and the CSV bulk file hash alike. Text in `extra` (`cik`, links) is not hashed.
- Each curated build is one observation. A build's rows have `revision` 0 and `first_seen_at` = the ingest's retrieval time. Keeping revision numbering out of the curator keeps a build a function of one ingest (its id is derived from the raw content and the curator version), instead of depending on whatever else is in the lake.
- The loader orders observations of one period by (`first_seen_at`, build id), drops an observation whose hash equals the one just before it, and numbers the rest 0, 1, … . A value that changes and changes back is three versions.
- Known limit: an FMP change to its field set (a new numeric field) changes every hash. The re-pull comparison separates that case (`FIELDS_ONLY`) from changed numbers (`VALUES_CHANGED`), so it is visible before it is mistaken for restatements.

## 7. Open questions

1. A US holiday calendar would make US `available_at` exact. FMP's `holidays_by_exchange` covers about a year only (doc 05).
2. Whether to use `accepted_at`'s time of day once FMP confirms its time zone. It would let a filing accepted before the open be used the same day.
3. The ESTIMATED lags are a proposal set here; doc 11 says "set per market in the story". They are the same for both markets because both regimes have similar deadlines.
