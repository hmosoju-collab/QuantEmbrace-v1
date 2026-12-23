# E15-S3 — Survivorship-free US universe: coverage on real data (preview)

Status: PREVIEW, 2026-12-22 (rerun after the duplicate-addition rules; membership curator version 4). Built on unapproved quarantine data in a scratch data root; nothing was
promoted and nothing was written under `backtest-data/lake*`. How the inputs were made:
`E12-S2-membership-preview.md`.

Code: `services/backtesting/us_universe.py`.

```python
universe = USUniverse.from_lake(data_root, membership_build="…", instruments_build="…",
                                symbol_changes_build="…", current_build="…")
universe.members(date(2010, 6, 30), follow_renames=True)   # [Member(symbol_raw, instrument_id | None, …)]
universe.coverage_by_year(range(2005, 2027), follow_renames=True)
```

## 1. What the loader does

- Reads PINNED builds only: membership and instruments are both required by id. It refuses a membership
  build mapped with a different instruments build (the curator version names it) and refuses preview builds
  unless `allow_unapproved=True`.
- Returns every spell covering the date, delisted names included, with the raw ticker always given and the
  `instrument_id` the membership curator resolved, or None.
- `start_known=False` marks a spell whose start is not in the source. By default such spells count from their
  earliest possible start; `include_unknown_start=False` leaves them out.
- An id is given for a date only if the instrument row is valid on it. A spell is mapped on one date, and FMP's
  log can carry one ticker across companies (`FOXA` "added 2004"; today's Fox Corporation is listed from 2019),
  so a row whose dates come from identity evidence and do not cover the date is withheld (`withheld_id`). A row
  whose start is the company's own rename into the ticker (Ball: `BLL` → `BALL` in 2022) is checked against its
  listing date instead.
- With a symbol-changes build, `follow_renames=True` retries an open spell that has no id along the renames of its
  ticker made after the spell began (BK → BNY, FI → FISV, EQR → VMRK, MMC → MRSH, SATS → ECHO).
- With the current-list build, an open spell whose ticker (or the ticker its renames lead to) is not on today's
  list keeps no id: its removal is missing from the log, and today's holder of the raw ticker may be another
  company (`PARA` now names Parabolic Technologies).
- No name is compared anywhere; nothing is guessed.

Preview builds used: membership `3c536aeb0038ae6b`, instruments `64434d1d480e85ac` (US extension of
`b282c18839900634`), symbol changes `1d00186ae3b82c5a`, current list `b1d781bd3c58f540`.

## 2. Coverage by year

At 31 December (2026: the as-of date 2026-12-21), with renames followed and the current list checked,
spells of unknown start included:

| Year (date) | Members | With id | Share | ISIN-based | Symbol-based | Id row undated | No id | of which id withheld | Start unknown | Via rename |
|---|---|---|---|---|---|---|---|---|---|---|
| 1957 (1957-12-31) | 492 | 236 | 48.0% | 27 | 209 | 206 | 256 | 51 | 287 | 0 |
| 1965 (1965-12-31) | 495 | 238 | 48.1% | 29 | 209 | 206 | 257 | 52 | 287 | 0 |
| 1975 (1975-12-31) | 495 | 252 | 50.9% | 53 | 199 | 197 | 243 | 46 | 231 | 0 |
| 1985 (1985-12-31) | 492 | 327 | 66.5% | 141 | 186 | 182 | 165 | 17 | 131 | 0 |
| 1990 (1990-12-31) | 493 | 337 | 68.4% | 164 | 173 | 166 | 156 | 18 | 108 | 1 |
| 1995 (1995-12-31) | 491 | 341 | 69.5% | 189 | 152 | 145 | 150 | 16 | 90 | 2 |
| 2000 (2000-12-31) | 494 | 375 | 75.9% | 254 | 121 | 111 | 119 | 13 | 54 | 2 |
| 2005 (2005-12-31) | 498 | 405 | 81.3% | 297 | 108 | 93 | 93 | 12 | 32 | 4 |
| 2008 (2008-12-31) | 497 | 427 | 85.9% | 341 | 86 | 72 | 70 | 10 | 23 | 4 |
| 2010 (2010-12-31) | 497 | 438 | 88.1% | 362 | 76 | 63 | 59 | 9 | 19 | 4 |
| 2015 (2015-12-31) | 502 | 459 | 91.4% | 418 | 41 | 28 | 43 | 6 | 12 | 4 |
| 2020 (2020-12-31) | 501 | 487 | 97.2% | 481 | 6 | 4 | 14 | 1 | 3 | 4 |
| 2025 (2025-12-31) | 500 | 496 | 99.2% | 495 | 1 | 0 | 4 | 1 | 0 | 4 |
| 2026 (2026-12-21) | 500 | 498 | 99.6% | 497 | 1 | 0 | 2 | 2 | 0 | 4 |

Columns: "With id" counts any `instrument_id`; "ISIN-based" is the share a backtest can tie to a listing;
"Id row undated" counts ids of rows FMP knows nothing about (symbol only, no dates, and no FMP price history
under that ticker); "No id" includes the withheld ones.

Mid-year 2005–2026 (the window of the pre-registered E16-S3 rerun): share of members with an id 79.7% at the
lowest, 91.7% on average; share with an ISIN-based id 57.4% at the lowest, 82.8% on average.

Without renames and without the current-list check, 2005: 402 with an id (80.7%); 2026: 496 (99.2%).
With unknown starts left out, 2005 has 466 members (384 with an id, 82.4%) and 1957 only 205 (93 with an id).

Members today: 500 against 503 on the current list (9 current tickers have no open spell, 6 open spells are
renamed tickers: E12-S2 §3).

## 3. What the gaps are, by cause (2005-12-31, 93 members without an id)

- 12 are withheld because the row's dated evidence starts later: Fox Corporation (`FOXA`, 2019), Sunoco LP
  (`SUN`, a different company from the S&P's Sunoco), JX Luxventure (`LLL`, not L-3), Parabolic Technologies
  (`PARA`, a stale open spell), and rows whose FMP IPO date is too late (Snap-on 2017, Broadcom Corp., Starwood,
  Computer Sciences, Bank of New York Mellon 2007, Trane/`IR` 2020, `CPWR`, `WRK`). The same per-date guard covers
  open merged spells (duplicate additions) such as WFC and CSX before their FMP-dated start.
- Closed merged spells whose start the instrument's dates do not cover are left unmapped (12 spells; E12-S2 §2),
  among them CB (1976–2008) and JCI (1986–2009) alive in 2005.
- The rest are spells whose ticker's only dated rows do not cover the spell's last day (the old company is not in
  FMP's files, and today's holder of the ticker listed later), for example `AA` (old Alcoa), `ACV`, `AET`, `APC`.
  These are tickers reused by other companies; leaving them unmapped is correct.

The duplicate-addition rule (E12-S2 §2) removed the 62 pairing-ambiguous spells of the first preview and the 22
stale open spells that inflated the count (522 members today then, 500 now).

## 4. Known wrong mappings

`C` from 1957 to 1998-11-11 (Chrysler, merged with a 1988 duplicate addition) is left unmapped: Citigroup's
dates do not cover the 1957 start. Citigroup is not a member after 1998 in this universe; that, with `CVX` and
`T`, is a listed known gap (no current-list repair, by decision).

`T` on dates before 2005-11-18 resolves to AT&T Inc. (our lake row). The S&P member was AT&T Corp. The lake row's
own dates (from 2005-01-01) cover the spell's last day, and the base row is kept unchanged by design. The US
extension report lists the nine base rows with a dated rename inside their lake years (BKNG, CB, META, MS, NEE,
QQQ, RTX, SCHW, T).

## 5. Not done here

- Prices for these instruments. Only 97 tickers have bars in our lake; E10-S1 (FMP US price backfill) is the next
  step, and the 518 tickers FMP knows nothing about will have no prices from FMP at all.
- `qe` loaders (E16-S1) `[PLANNED — not yet implemented]`; this module is the reader they would call.
- The pre-registered survivorship rerun (E16-S3) `[PLANNED — not yet implemented]`.

> **Update 2026-12-22 (review finding #6):** `include_unknown_start` no longer has a default — every caller of
> `USUniverse` / `qe.data.universe.IndexUniverse` must choose it, and the choice is recorded. Figures above used `True`.
