# E12-S2 — S&P 500 membership and US reference tables: preview on real data

Status: PREVIEW, 2026-12-22 (rerun after the operator's duplicate-addition rules; membership curator version 4). Nothing was promoted and nothing was written under `backtest-data/lake*`.
The Wave 1 quarantine ingests (`ingest_date=2026-12-21`, all gate reports PASS, none approved) were
curated into PREVIEW builds under a scratch data root that holds copies of
`lake/reference/instruments` and `lake/reference/fmp_profiles` and a link to the real quarantine area.

Code: `services/backtesting/providers/fmp/curators_reference.py` (curators),
`services/backtesting/instrument_us.py` (US extension of the instrument master and preview staging),
`scripts/backtest/build_instrument_master.py` (`stage-preview`, `extend-us`).

## 1. What each dataset becomes

| Dataset | Curated table | Rows (preview) | Key |
|---|---|---|---|
| `delisted_companies` | `lake/reference/fmp_delisted` | 17,224 (17,455 landed; 231 exact repeats across pages stored once) | `fmp_symbol`, `delisted_date` |
| `symbol_changes` | `lake/reference/fmp_symbol_changes` | 5,704 | `change_date`, `old_symbol`, `new_symbol` |
| `sp500_constituent` | `lake/reference/fmp_sp500_current` | 503 | `fmp_symbol` |
| `sp500_constituent_history` | `lake/reference/index_membership/dataset=sp500_constituent_history` | 1,773 spells | `index_id`, `member_symbol_raw`, `effective_from` (`INDEX_MEMBERSHIP`, doc 08 §4) |

The first three are provider views (what FMP states, in our column names). The membership table is
checked with `reference_tables.validate_rows(INDEX_MEMBERSHIP, …)` inside the curator. Preview build ids:
delisted `1cf254e61d7ded37`, symbol changes `1d00186ae3b82c5a`, current list `b1d781bd3c58f540`,
membership mapped with the extended instrument master `3c536aeb0038ae6b`
(curator version `4+instruments=64434d1d480e85ac`).

## 2. Spells reconstructed from the change log

The change log has 1,536 rows (1957-03-04 to 2026-12-21): 1,233 replacements, 262 additions only,
41 removals only, giving 2,769 add/remove events. Rules (module docstring has the full text): a
ticker is a member from the day it is added; a removal on day R makes R − 1 its last day; removals
are processed before additions on the same day.

Duplicate additions (operator decision 2026-12-22): a ticker added again while its spell is still open,
with no removal in between, is a log artifact, not a second membership. It is merged into the open spell
(start = the earliest addition) and `change_reason` starts with `DUPLICATE_ADD:` and names the repeated dates.
A CLOSED merged spell (its removal may belong to an earlier company) is mapped only when the resolved
instrument's own dated evidence covers the spell's START (the same instrument resolves strictly on
`effective_from`); otherwise `instrument_id` stays null and the spell is listed
(`summary()["duplicate_add_spells_unmapped"]`). An OPEN merged spell maps normally; the universe loader
withholds its id on dates the row's dated evidence does not cover. Dates only, no names. A removal of a ticker on the same day it was already removed, with
nothing open, is the matching repeated record and closes nothing.

| Figure | Count |
|---|---|
| Spells | **1,773** for 1,625 raw tickers (136 tickers have more than one spell) |
| Closed / still open | 1,273 / 500 |
| Spells with a merged duplicate addition | 29 (29 repeated additions) |
| Start not in the source (a removal with no earlier addition) | **307** |
| Pairing ambiguous | 0 (no case is left unpairable under the rules above) |
| Rows where the text date disagrees with the ISO date | 1 (2003-07-17 vs "July 7, 2003"; the ISO date is used) |

Start not in the source. The table requires `effective_from`, so such a spell holds the earliest
possible start (the day the ticker's previous spell ended, else 1957-03-04) and its `change_reason`
starts with `added: not in the source`. Most are 1957 members missing from the log: the log lists
only 205 additions on 1957-03-04. Counting them as members from their earliest possible start gives
492 members at the end of 1957 and 491–502 in every year after; leaving them out gives 205 in 1957
and 466 in 2005. The count check supports treating most of them as early members, but their start
remains unproven and loaders must say which choice they make (`us_universe.py` does).

What the merge rule costs. Where the log really reused a ticker, the merged spell belongs to the
earlier holder and closes at its removal. `C`: Chrysler from 1957, Citigroup "added" as `C` in 1988,
Chrysler removed in 1998. The merged spell is 1957-03-04 – 1998-11-11; Citigroup's row is dated from its
1977 IPO, which does not cover the 1957 start, so the spell stays **unmapped** (not given to Citigroup).
Citigroup has no open spell, so `C` is not a member today: a listed known gap, with `CVX` and `T`.

Of the 29 merged spells, 17 are mapped and 12 stay unmapped, all closed: AAL (1957–1997), ATI, C, CB
(1976–2008), JCI (1986–2009), LO, MRO, S (1957–1983), SB, UA, WB, WOR.

## 3. Cross-check against the current list (not used to build spells)

| | Count |
|---|---|
| Current constituents | 503 |
| Raw tickers with an open spell | 500 (500 open spells) |
| In both | **494** |
| Current but not open in the reconstruction | 9: `BNY`, `C`, `CVX`, `ECHO`, `FISV`, `MRSH`, `SKYD`, `T`, `VMRK` |
| Open in the reconstruction but not current | 6: `BK`, `EQR`, `FI`, `MMC`, `PARA`, `SATS` |

So 503 − 9 + 6 = 500 members today. The differences have two causes:

- Renames the log did not follow (6 pairs): BK→BNY, EQR→VMRK, FI→FISV, MMC→MRSH, SATS→ECHO, and Paramount
  (PARA) now Skydance (SKYD). The `symbol_changes` table has dated records for the first five; the universe
  loader follows them for open spells.
- Tickers the log relabels across companies: `C` (above), `T` (AT&T Corp's removal in 2005 closes the only `T`
  spell; SBC's adoption of `T` is not in the log) and `CVX` (Chevron added as `CVX` in 1957, but the 1976
  removal under `CVX` is Cleveland Electric's).

The stale duplicate spells of the first preview (AAL, AH, CHG, CTX, IK, LO, MRO, WOR) are gone.

Evidence about how FMP labels tickers: removal records carry the ticker in use at the time (Chrysler
`C` in 1998, Cleveland Electric `CVX` in 1976, AT&T Corp `T` in 2005); addition records are often
relabelled with a later ticker (Citigroup `C` in 1988, Fiserv `FI` in 2001, Paramount `PARA` in 1994,
Ball `BALL` in 1984). So a closed spell is mapped on its last day and an open spell on the retrieval
date, and the mapping is strict: the instrument row's dates must cover that day.

## 4. Mapping spells to instruments

With the base master (`b282c18839900634`, 97 US rows) only 74 of 1,773 spells resolve. With the US
extension (§5) built on it:

| | Spells | Share |
|---|---|---|
| With an `instrument_id` | **1,306** | 73.7% |
| — ISIN-based id with dates from identity evidence | 644 | |
| — ISIN-based id, our lake row (year precision) | 74 | |
| — symbol-based id with dates (delisted holders, collisions) | 34 | |
| — symbol-based id with no dates (tickers FMP knows nothing about) | 554 | |
| Without an `instrument_id` | **467** | 26.3% |
| — closed merged spells whose start the instrument's dates do not cover | 12 | |
| — no instrument row of that ticker covers the resolution date | 455 | |

Closed spells: 810 of 1,273 mapped. Open spells: 496 of 500. Unmapped closed spells by the decade they
ended: 1970s 76 of 192, 1980s 117 of 250, 1990s 87 of 213, 2000s 108 of 282, 2010s 58 of 210, 2020s 17 of 126.

"No row covers the date" is the strict rule working: for example `A` (1957–1977, today Agilent, listed
1999), `AA` (old Alcoa until 2016-10-31; the new Alcoa holds `AA` from 2016-11-01), `ACV`, `AET`, `APC`.
Such a spell is left unmapped rather than given to today's holder of the ticker.

The 14 current members that had no id in the first preview: **13 now have an ISIN-based id today** (CB, CMI,
CSX, GEN, HIG, IR, JCI, NOC, NSC, OXY, PM, USB, WFC); `C` is not a member today (§2). For their open merged spells
the universe loader withholds the id on dates before the row's dated evidence (E15-S3).

Examples (`effective_from` – `effective_to` → `instrument_id`):

| Raw | Spell | Mapped to | Why |
|---|---|---|---|
| `AAPL` | 1982-11-18 – open | `US0378331005@NASDAQ` | open, resolved on 2026-12-21 |
| `IBM` | 1957-03-04 – open | `US4592001014@NYSE` | same |
| `IK` | 1957-03-04 – 1993-07-11, duplicate addition 1972 merged | `US:IK@undated` | FMP knows nothing about `IK` |
| `C` | 1957-03-04 – 1998-11-11, duplicate addition 1988 merged | none | Citigroup's dates (from 1977) do not cover the 1957 start |
| `GR` | 1957-03-04 – 2012-07-29 | `US:GR@undated` | Goodrich; FMP has no profile or delisting record for `GR` |
| `FOXA` | 2004-12-17 – open | `US35137L1052@NASDAQ` (Fox Corporation) | the loader withholds it before 2019-03-19, see E15-S3 |
| `T` | 1983-12-01 – 2005-11-17 | `US00206R1023@NYSE` (AT&T Inc.) | **wrong company**: see §6 |

## 5. Instrument master US extension (preview build `64434d1d480e85ac`)

Base `b282c18839900634` (3,809 rows, schema 1) plus FMP evidence → 5,365 rows, schema 2. All 3,809 base
rows are copied unchanged except `schema_version` (the build stops otherwise). Universe: 1,653 tickers =
1,625 raw tickers in the change log + 6 current constituents not in the log + base US rows (the same set
as `docs/fmp/evidence/universes/us_universe.txt`).

| Figure | Count |
|---|---|
| Tickers with an FMP profile | 1,132 |
| Tickers only in the delisted list | 3 |
| Tickers in neither | **518**, all S&P members (one undated symbol row each) |
| US rows added | 1,556: 815 current holders, 210 merged (inactive profile + its own delisting record, matched on the exact IPO date), 10 inactive profiles with no delisting record, 3 delisted only, 518 membership only |
| ISIN-based / symbol-based | 939 / 617 |
| With dates (DAY, enforced by the resolver) / no date at all | 1,036 / 520 |
| Current holder's start bounded by a dated rename into or out of the ticker | 182 |
| ISIN collisions (one company under its old and new ticker) | 7: ABC/COR, BK/BNY, CHK/EXE, EQR/VMRK, GPS/GAP, MMC/MRSH, USM/AD. The current listing takes the ISIN id; the old ticker keeps a symbol id with `sources.same_isin_as` |
| Profiles on an exchange other than NASDAQ/NYSE/AMEX (symbol-based, venue `US`) | 38 (mostly CBOE and OTC) |
| Tickers with two holders separated by dates (clean reuse) / ambiguous | 0 / 0 in this data |

FMP gives at most one holder per ticker in these files: every delisted record of a universe ticker that
also has a profile is the profile's own company (210 merged by equal IPO date). Reuse in this data is
seen only through dated renames (182 bounded starts) and through the strict dates, not through two
FMP records of one ticker. The synthetic tests cover the two-holder case.

The 518 (the orchestrator's estimate was 521): tickers FMP lists in neither `profile_bulk` nor the
delisted list. Nearly all left the index before 2020. They get a row so that the universe can name them,
but nothing about who held the ticker when, and FMP has no price history under those tickers.

## 6. Known limits and wrong mappings

- **Base lake rows are kept as they are.** Nine base US rows have a dated rename of their ticker inside our
  lake years (BKNG, CB, META, MS, NEE, QQQ, RTX, SCHW, T). A membership spell of the earlier holder that ends
  inside the lake years still resolves to the lake row. `T` is the known case: AT&T Corp's spell
  (1983–2005-11-17) maps to AT&T Inc. The extension lists these rows; fixing them means splitting a base
  row, which this story does not do.
- FMP's `ipoDate` is sometimes the first date of its price data rather than the listing (Snap-on 2017,
  Bank of New York Mellon 2007). Those rows start too late: unmapped, never mapped to another company.
- A rename bound can be too strict (FMP records when-issued renames such as `CASY` → `CASYV` in 2010).
- Pre-2020 leavers are thin: FMP's delisted list is 95.8% dated 2020 or later.

## 7. Open questions for the operator

0. Decided 2026-12-22: closed merged spells are mapped only when the instrument's dates cover the start; open
   merged spells map normally and are guarded per date by the loader.
1. `effective_from` for a spell whose start is not in the source: the approved schema requires a date, so the
   earliest possible date is stored and `change_reason` marks it. A cleaner fix is an additive schema change
   (for example `effective_from_quality`), which belongs to `reference_tables.py` (E08-S2).
2. Promotion order: the membership curator's version names the instruments build it was mapped with, and the
   US extension reads a membership build. The order that works: promote the three provider views and the
   membership (mapped with the current base), build the extension, then promote the membership again mapped
   with the extension.
