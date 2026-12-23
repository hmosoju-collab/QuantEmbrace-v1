# E12-S3 follow-up — NSE corporate-action ledger v2 (`nse-ca-v2`, detector `ca_detect/2`)

Date: 2026-12-22 (approved by the operator the same day). Status: **written, not adopted.**
`governance/corporate_actions/nse-ca-v2.json` is a new version beside v1. **v1 is unchanged**: the
same bytes (sha256 `3928406c…`) and the same digest (`f2cef149…`). Every consumer still reads v1,
including `configs/qe_ai_research_*.yaml` (`corporate_actions: v1`), `lake_quality_scan.py`,
`probe_fmp_api.py` and `fmp_disagreement_report.py`. `build_corrected_lake.py` reads no ledger at all.
Switching any consumer to v2 is a separate operator decision. Until then, a config pinned to `v2` is
refused: the v1 reader rejects schema `corporate_action_ledger/2`, so it fails closed.

No network calls were made. Nothing was written under `backtest-data/`, and `.env` was not read.
The lake files and the FMP build were checked for iCloud eviction first: none were `dataless`.

## Why v1 missed real splits

v1 snaps the one-day **close** ratio to a clean ratio within 2.5%. On NSE the base price is adjusted
**before the open**, so the open carries the share-count change. The rest of the session carries the
stock's own move:

| | prev close | open | close | open / prev | close / prev |
|---|---|---|---|---|---|
| TATASTEEL 2022-07-28 (10:1) | 959.40 | 98.10 | 100.35 | **0.1023** | 0.1046 (4.6% off) |
| IRCTC 2021-10-28 (5:1) | 4,130.15 | 817.00 | 913.50 | **0.1978** | 0.2212 (10.6% off) |

Measured against the 377 FMP share-count rows in the window that have NSE prices and a
detectable factor:

| Measure (within 2.5% of FMP's factor) | Rows |
|---|---|
| close ratio (v1's measure) | 138 |
| close ratio ÷ day's median close ratio (market-adjusted) | 135 |
| opening gap | 220 |
| opening gap ÷ day's median opening gap | **225** |

**Market-adjusting the close ratio alone does not help on balance.** It recovers some events
(AMIORG, BLS, FIEMIND, HGS and others) but loses others that the raw ratio catches (ELGIEQUIP,
KNRCON, SBC). On balance it finds no more than v1 does. The gain comes from the opening gap. v2 therefore uses all three
measures: the raw close (so every v1 event is re-examined), the market-adjusted close, and the
market-adjusted opening gap.

## The v2 design (`qe/ai/tools/corporate_actions_v2.py`)

- **Candidate:** the raw close ratio or the raw opening gap is ≤ 0.75 or ≥ 1.35. The market guard
  is v1's: the median |move| that day is below 5%.
- **Snap:** at least one of the three measures is within 2.5% of a target. The targets are v1's clean
  ratios, plus the same-day FMP factors for that instrument. An FMP factor is used only when the
  NSE price matches it; `snap_source` is then `FMP_TERMS`, and this happened 29 times.
- **Plausibility checks.** An event that fails one goes to `demoted`, with the reason. None of these
  checks uses FMP:
  1. **Tick size.** The move that snapped is more than two ₹0.05 ticks.
  2. **Price band.** The close is within 20% of the adjusted base (previous close × ratio), with one
     tick of rounding slack. VISHWARAJ and TALBROAUTO closed exactly at +20% after their splits and
     pass.
  3. **Opening basis.** The open is nearer the new price basis than the old one. This check has no
     parameter.
- **Confidence.** HIGH when the price snap is corroborated by volume (v1's rule) or by an FMP row
  on the same date. Otherwise MEDIUM.
- **FMP terms within the price band** (`price_evidence: WITHIN_BAND_OF_FMP`). These events are
  always MEDIUM. When nothing snaps, but FMP has a same-day row and an NSE measure of a candidate
  break is within 20% of FMP's factor, the event is entered at FMP's factor. This mostly covers
  small caps that open or close at a circuit limit of the adjusted base, for example AARTIDRUGS
  2020-09-30: 0.2625 = 0.25 × 1.05. NSE prices alone would not enter these events, so they are
  never HIGH.
- **Same-day split + bonus.** These are split into components only when FMP supplies one:
  - If FMP's rows multiply to the NSE ratio, there is one entry per row.
  - If FMP has one row and the remainder is a clean ratio, there is the FMP row plus a MEDIUM
    `RESIDUAL` entry.
  - Without FMP the event stays one entry.

  Six days are decomposed: 360ONE, LINC, BAJFINANCE, NAZARA, BAJAJFINSV and SILVERTUC.
- **FMP rows that NSE prices do not show never become entries.** They are listed under
  `fmp_only_not_confirmed_by_nse_prices`, with the reason:

  | Reason | Rows |
  |---|---|
  | No lake price on the ex-date or the session before it | 212 |
  | Factor between 0.75 and 1.35 | 82 |
  | No break within 2.5% of any ratio, and none within 20% of FMP's factor | 23 |
  | A same-day break at a different ratio | 1 |
- **Evidence on every entry:** all three measures, the measure that snapped and its deviation, the
  volume ratio, the volume and FMP flags, the FMP rows, the component and notes. v1's core fields
  are kept, so readers of those fields work unchanged. The header records what changed and why, a
  digest over the whole document, and the diff against v1.

The detector is reproducible. The v1 detector, run on the same verified panel (snapshot
`ds-55f743b2f32a4243`, re-hashed), reproduces `nse-ca-v1` exactly: 249 of 249 events.

```
python scripts/backtest/detect_corporate_actions.py --version v2 --detector 2 \
  --fmp backtest-data/lake/reference/corporate_actions/dataset=splits_in/build=f78a0d15bb6d2eae \
  --instruments-build eb4f63ce5c8022df --compare-to v1
```

## v1 vs v2

| | v1 | v2 |
|---|---|---|
| Entries (symbol-dates) | 249 (249) | 488 (482) |
| HIGH / MEDIUM | 201 / 48 | 370 / 118 |
| Snapped by opening gap / close / market-adjusted close | — / 249 / — | 301 / 89 / 98 |
| FMP-corroborated / volume-corroborated | — | 393 / 443 |
| v1 events carried / demoted | — | 206 / 43 |
| Added (symbol-dates) | — | 276 |

The 276 added symbol-dates break down as follows:

| Added events | Count |
|---|---|
| HIGH on a strict NSE snap, FMP-corroborated | 146 |
| MEDIUM on FMP terms within the price band | 103 |
| From NSE prices only, with no FMP row | 29 (26 HIGH by volume, 3 MEDIUM) |

Changes to v1 events:

| Change | Count | Events |
|---|---|---|
| MEDIUM → HIGH (FMP corroborates) | 8 | BANKBEES, DRREDDY, MAZDOCK, MON100, NAUKRI, NAVA, RELIANCE, ZYDUSWELL |
| Ratio changed to FMP's terms (the opening gap matches them) | 2 | BASML 0.667 → 0.645 (31:20), HARDWYN 2024-12-27 0.667 → 0.714 (7:5) |
| Split into components | 4 | 360ONE, LINC, BAJFINANCE, NAZARA |

### Demotions (43 v1 events; 33 more candidates never entered)

| Event | v1 | Evidence | Reason |
|---|---|---|---|
| ZEEL 2024-01-23 | HIGH, 0.667 | Opened at 208.30 after 235.00 (gap 0.886); closed at 155.95 | Opened on the old basis: a crash during the session, not a share-count change |
| IBULHSGFIN 2020-03-19 | HIGH, 0.667 | Opened at 122 after 135.45 (0.901); closed at 89.75; COVID-crash week | Same |
| UVSL (25 events), KSERASERA (16), 2019–20 | 10 HIGH, 31 MEDIUM | Prices between ₹0.05 and ₹0.15 | Tick-size artefacts: one ₹0.05 tick is a ratio of 0.5 to 2.0 |

YESBANK 2020-03-16 and IDEA 2020-03-18 snap after market adjustment (March 2020). Both opened on
the old basis, so they were never entered.

**Not demoted: ABFRL 2025-05-22 and M&MFIN 2020-07-22.** They stay HIGH. Their opening gaps are
9.3% and 11.1% from the clean ratio. Confirmed splits fall in the same range: MINDAIND 9.4%,
360ONE 10.5%, ETFs up to 21.6%. Their volume corroborates. The price and volume evidence cannot
tell them apart from a share-count action, and FMP's absence is not evidence: FMP misses real 2025
splits too. The reviewer's reading (a demerger for ABFRL, a rights issue for M&MFIN) is plausible
but is *inference*: confirming it needs an NSE announcements source. Either way, the break is non-economic, so flagging it is the conservative
choice.

## Reconciliation against v2: same gate, threshold unchanged

Inputs for every run: the promoted FMP build `f78a0d15bb6d2eae` and instrument master
`eb4f63ce5c8022df`. The v1 re-run on these inputs reproduces the original 130 of 148.

| Ledger | HIGH matched | Rate | Verdict | MEDIUM | FMP-only (detectable) |
|---|---|---|---|---|---|
| `nse-ca-v1` | 130 / 148 | 87.8% | FAIL | 8 / 10 | 566 (360) |
| v2 detector with FMP switched off (sensitivity) | 246 / 275 | **89.5%** | FAIL | 16 / 19 | 439 (233) |
| `nse-ca-v2`, HIGH entries whose HIGH does not depend on FMP | 246 / 269 | 91.4% | — | — | — |
| **`nse-ca-v2`** | **290 / 313** | **92.7%** | **PASS** | 106 / 110 | 316 (137) |

Full report: `E12-S3-reconciliation-v2.md` / `.json`. The original `E12-S3-reconciliation.*` is
untouched.

**Read the PASS with care.** The gate measures agreement with FMP, and v2 uses FMP for
corroboration. Of the 313 compared HIGH entries, 44 depend on FMP: 19 raised by FMP, 22 at FMP's
terms and 6 components. These match by construction. Two numbers are independent of FMP:

- **89.5%.** The same detector with FMP switched off still falls just short of 90%; two more
  matches would pass it. Of its 29 misses, 18 are the probable FMP gaps listed below. Seven are ratio
  disagreements: four combined split + bonus days where FMP lists only one part (BAJAJFINSV,
  360ONE, LINC, BAJFINANCE), two where FMP gives non-standard terms (BASML, HARDWYN), and
  JINDWORLD. The other four are M&MFIN, ABFRL, FMCGIETF and AJMERA's one-day date difference.
- **91.4%.** This counts only the v2 HIGH entries whose confidence comes from NSE price and volume
  alone.

The honest summary: the NSE-only improvement is real, and FMP-only detectable rows fall from 360 to 137.
v2 does not, by itself, prove that FMP's splits are reliable enough to lift the FMP build's
`backtest_eligible: false`.

The 23 HIGH entries still unmatched in v2:

| Group | Events |
|---|---|
| No FMP row: probably FMP missing them, 2025 small and mid caps (*inference*) | WEL, AGIIL, VIMTALABS, ANUHPHR, FISCHER, UNIVASTU, ABINFRA, MONEYBOXX (all from v1); RPEL, KAMDHENU, SHRIRAMFIN, SENCO, BSE, VMART, GOKULAGRO, ROLEXRINGS, INFOBEAN, GENESYS (new) |
| Possibly not a share-count action | M&MFIN, ABFRL (see above) |
| ETF | FMCGIETF |
| Date disagreement | AJMERA: NSE 2026-01-14, FMP 2026-01-15 |
| Ratio disagreement | JINDWORLD 2025-02-28: close says 0.25, open says 0.21, FMP says 0.2 |

## Spot-checks against lake prices

14 added events. Each row was read directly from the `lake_v2/nse-cal-v1` Parquet files, apart
from the detector, and matches the ledger's prev close and close. The volume column is relative
to the median of the prior 20 sessions.

| Symbol | Ex-date | Prev close | Open | Close | Open / prev | Close / prev | Volume | v2 | Snap | FMP |
|---|---|---|---|---|---|---|---|---|---|---|
| TATASTEEL | 2022-07-28 | 959.4 | 98.1 | 100.35 | 0.1023 | 0.1046 | 17.1× | 0.1 HIGH | gap | yes |
| IRCTC | 2021-10-28 | 4130.15 | 817 | 913.5 | 0.1978 | 0.2212 | 7.8× | 0.2 HIGH | gap | yes |
| CANBK | 2024-05-15 | 566.55 | 116.25 | 119 | 0.2052 | 0.2100 | 7.2× | 0.2 HIGH | gap | yes |
| SHRIRAMFIN | 2025-01-10 | 2809.85 | 566 | 532 | 0.2014 | 0.1893 | 6.2× | 0.2 HIGH | gap | **no** |
| BSE | 2025-05-23 | 6996.5 | 2358 | 2448 | 0.3370 | 0.3499 | 5.2× | 0.333 HIGH | gap | **no** |
| KAMDHENU | 2025-01-08 | 479.3 | 48.25 | 44.5 | 0.1007 | 0.0928 | 22.3× | 0.1 HIGH | gap | **no** |
| AMIORG | 2025-04-25 | 2202.5 | 1118 | 1069.8 | 0.5076 | 0.4857 | 1.4× | 0.5 HIGH | market-adjusted close | **no** |
| VISHWARAJ | 2021-10-21 | 181.45 | 36 | 43.55 | 0.1984 | 0.2400 (+20% circuit) | 24.0× | 0.2 HIGH | gap | yes |
| TALBROAUTO | 2023-10-27 | 1047.65 | 213.3 | 251.45 | 0.2036 | 0.2400 (+20% circuit) | 22.5× | 0.2 HIGH | gap | yes |
| BAJAJFINSV | 2022-09-13 | 17138 | 1755 | 1784.75 | 0.1024 | 0.1041 | 27.1× | 0.2 HIGH + 0.5 MEDIUM residual | gap | 5:1 only |
| AARTIDRUGS | 2020-09-30 | 2938.4 | 771.3 | 771.3 | 0.2625 | 0.2625 | 1.5× | 0.25 MEDIUM | within band | yes |
| ADANIPOWER | 2025-09-22 | 709.4 | 148.2 | 170.25 | 0.2089 | 0.2400 | 35.5× | 0.2 MEDIUM | within band | yes |
| NYKAA | 2022-11-10 | 1060.3 | 167 | 188.25 | 0.1575 | 0.1775 | 78.7× | 0.167 MEDIUM | within band | yes |
| HARDWYN | 2023-06-05 | 622.1 | 51.3 | 51.1 | 0.0825 | 0.0821 | 40.4× | 0.1 MEDIUM | within band | yes |

How the spot-checks read:

- **Clear share-count breaks.** Every row shows one, with a volume jump in 12 of 14.
- **Weak volume.** AMIORG's volume (1.4×) sits exactly at v1's corroboration threshold for 1:2.
  Its HIGH rests on that and is an *inference*. AARTIDRUGS also has weak volume (1.5×).
- **Uncertain ratio.** HARDWYN 2023-06-05 is 18% below FMP's 10:1. The event is real, but its ratio
  is uncertain, which is why it is MEDIUM.
- **FMP dates and terms.** FMP lists VISHWARAJ 5:1 twice: on 2021-10-21, where NSE shows the
  break, and on 2021-09-08, where NSE shows none (close ratio 0.986). The 10-21 row corroborates
  the v2 entry; the 09-08 row is FMP-only. BAJAJFINSV is a 1:5 split plus a 1:1 bonus; FMP lists
  only the split.

## Open questions for the operator

1. **Adopt v2 for any consumer?** This means switching `corporate_actions: v1` in the research
   configs and making the v1 reader accept schema 2, or adding a schema-2 reader. Not done here.
2. **Keep the WITHIN_BAND_OF_FMP tier?** It has 103 MEDIUM entries whose presence depends on FMP.
   They improve research flagging coverage. A stricter reading of ADR-045 would leave them as
   FMP-only.
3. **Demote ABFRL and M&MFIN?** That needs an NSE corporate-announcements source; prices cannot
   settle it.
4. **The 0.75 candidate threshold** excludes 4:3 bonuses whose break lands just above it. RECLTD,
   CUB, BRIGADE and HATSUN remain FMP-only. Lowering the threshold would be a v3 change, measured
   the same way.
5. **The 212 FMP rows that fall in lake gaps** cannot be confirmed by NSE prices until the lake is
   filled (for example HDFCBANK 2019-09-19).
6. **New HIGH events with no FMP row** (SHRIRAMFIN, BSE, KAMDHENU and others) look like FMP gaps.
   Confirming them needs NSE's own corporate-actions file.
