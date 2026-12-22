# Instrument master — coverage report with FMP enrichment (stories E08-S1, E12-S1) — PREVIEW

Preview id `dc7b13f759de0560` (no build exists under it) · schema v1 · builder v1. Built from our own evidence, then enriched from FMP profiles: PREVIEW of unapproved quarantine ingest `quarantine/fmp/dataset=profile_bulk/ingest_date=2026-12-21` (96,779 profiles; gate report: PASS; approval: none). Every count below is AFTER enrichment unless it says otherwise.

## FMP enrichment (story E12-S1)

> **PREVIEW — nothing was built.** These figures come from FMP data that is still in quarantine and has NOT been approved. They show what enrichment would do, so that the approval can be decided with the result in view. `build` refuses this source.

Source: PREVIEW of unapproved quarantine ingest `quarantine/fmp/dataset=profile_bulk/ingest_date=2026-12-21` (96,779 profiles; gate report: PASS; approval: none).

Profiles read: 96,779 (91,587 with a valid ISIN; 3,017 `.NS`, 4,488 `.BO`).

| Slice | Rows | With ISIN before | With ISIN after | Received an ISIN | With sector or industry |
|---|---|---|---|---|---|
| NSE EQ | 3,710 | 2,384 (64.3%) | 2,464 (66.4%) | 80 | 2,384 (64.3%) |
| US | 97 | 0 (0.0%) | 97 (100.0%) | 97 | 97 (100.0%) |

- **Values from the NSE master replaced by FMP: 0** (computed by comparing every row before and after; anything but 0 stops the build).
- NSE rows that already had an ISIN: 2,304 matched to FMP by ISIN, 0 by exact symbol (FMP gave no ISIN to compare), 63 with no FMP profile.
- BSE cross-listings recorded (`provider_symbols.fmp_bse`): 2,043.
- Conflicts — our ISIN against FMP's for the same symbol: 18. Ours is kept in every case.
  - BANSALWIRE: ours INE0B9K01025, FMP BANSALWIRE.NS says INE0B9K01033; ours kept, nothing taken
  - BLSE: ours INE0NLT01010, FMP BLSE.NS says INE0NLT01028; ours kept, nothing taken
  - DBEIL: ours INE0OPA01019, FMP DBEIL.NS says INE0OPA01027; ours kept, nothing taken
  - INTERARCH: ours INE00M901018, FMP INTERARCH.NS says INE00M901026; ours kept, nothing taken
  - JLHL: ours INE682M01012, FMP JLHL.NS says INE682M01020; ours kept, nothing taken
  - JSWDULUX: ours INE133A01011, FMP JSWDULUX.NS says INE133A01029; ours kept, nothing taken from JSWDULUX.NS (classification from AKZOINDIA.NS, matched by ISIN)
  - KAPSTON: ours INE542Z01028, FMP KAPSTON.NS says INE542Z01036; ours kept, nothing taken
  - KIRLPNU: ours INE811A01020, FMP KIRLPNU.NS says INE811A01038; ours kept, nothing taken
  - KMEW: ours INE0CJD01029, FMP KMEW.NS says INE0CJD01037; ours kept, nothing taken
  - KRISHANA: ours INE506W01012, FMP KRISHANA.NS says INE506W01020; ours kept, nothing taken
  - MBAPL: ours INE900L01010, FMP MBAPL.NS says INE900L01028; ours kept, nothing taken
  - MWL: ours INE0JYY01011, FMP MWL.NS says INE0JYY01029; ours kept, nothing taken
  - NARMADA: ours INE117Z01011, FMP NARMADA.NS says INE117Z01029; ours kept, nothing taken
  - POCL: ours INE063E01053, FMP POCL.NS says INE063E01061; ours kept, nothing taken
  - SPAL: ours INE212I01016, FMP SPAL.NS says INE212I01024; ours kept, nothing taken
  - TDPOWERSYS: ours INE419M01027, FMP TDPOWERSYS.NS says INE419M01035; ours kept, nothing taken
  - TEMBO: ours INE869Y01010, FMP TEMBO.NS says INE869Y01028; ours kept, nothing taken
  - VGL: ours INE273D01027, FMP VGL.NS says INE273D01035; ours kept, nothing taken
- FMP's `.NS` symbol differs from ours for the same ISIN: 3. Our symbol is kept; the classification is still taken.
  - ARIS: FMP lists INE0H9P01028 as ARISINFRA.NS
  - JSWDULUX: FMP lists INE133A01011 as AKZOINDIA.NS
  - SUDARCOLOR: FMP lists INE492A01029 as CLNINDIA.NS, HEUBACHIND.NS
- ISIN collisions (an ISIN FMP offers for a row is already on another row, or two rows ask for the same one): 16. No row is changed by these.
  - INE019J01013: wanted by NSE:SASTASUNDR (FMP SASTASUNDR.NS); already on NSE:HEALTHX; no row changed
  - INE0H9P01028: wanted by NSE:ARISINFRA (FMP ARISINFRA.NS); already on NSE:ARIS; no row changed
  - INE0M4D01010: wanted by NSE:SGLTL (FMP SGLTL.NS); already on NSE:SETL; no row changed
  - INE133A01011: wanted by NSE:AKZOINDIA (FMP AKZOINDIA.NS); already on NSE:JSWDULUX; no row changed
  - INE142K01011: wanted by NSE:AURUS (FMP AURUS.NS); already on NSE:LYPSAGEMS; no row changed
  - INE203Y01012: wanted by NSE:CRESTO (FMP CRESTO.NS); already on NSE:SILLYMONKS; no row changed
  - INE214T01019: wanted by NSE:LTIM (FMP LTIM.NS); already on NSE:LTM; no row changed
  - INE483S01020: wanted by NSE:INFIBEAM (FMP INFIBEAM.NS); already on NSE:CCAVENUE; no row changed
  - INE492A01029: wanted by NSE:HEUBACHIND (FMP HEUBACHIND.NS); already on NSE:SUDARCOLOR; no row changed
  - INE545A01024: wanted by NSE:HEGAM (FMP HEGAM.NS); already on NSE:HEG; no row changed
  - INE688J01023: wanted by NSE:EXCEL (FMP EXCEL.NS); already on NSE:LANDSMILL; no row changed
  - INE807F01027: wanted by NSE:SEQUENT (FMP SEQUENT.NS); already on NSE:VIYASH; no row changed
  - INE831A01028: wanted by NSE:ONIDA (FMP ONIDA.NS); already on NSE:MIRCELECTR; no row changed
  - INE844O01030: wanted by NSE:GUJENERGY (FMP GUJENERGY.NS); already on NSE:GUJGASLTD; no row changed
  - INF846K01W80: wanted by NSE:AXISGOLD (FMP AXISGOLD.NS), NSE:GOLDAXIS (FMP GOLDAXIS.NS); on no row yet; no row changed
  - INF846K01W98: wanted by NSE:AXISNIFTY (FMP AXISNIFTY.NS), NSE:NIFTYAXIS (FMP NIFTYAXIS.NS); on no row yet; no row changed
- NSE equity rows without an ISIN that were NOT filled: 1,246 — ended: 340, isin_collision: 18, no_fmp_profile: 883, year_gap: 5.
- US rows that were NOT filled: 0.
- US symbols with no usable FMP match: 0.
- Asset type where ours and FMP's disagree (ours kept): 0.
- One ISIN under several FMP symbols — rows with more than one `.NS` symbol: 113; with more than one `.BO` symbol: 125. One symbol is recorded per row (ours when it is among them, else the first by name); the others are kept in the report data.

Reasons a row was not filled: `no_fmp_profile` — FMP has no profile under exactly that symbol; `ended` — the symbol is absent from the lake's latest year, so FMP's current profile may be another company's; `year_gap` — the lake years are not contiguous (possible ticker reuse); `legacy_dir_unresolved` — the symbol itself is unconfirmed; `fmp_isin_missing_or_invalid`; `fmp_isin_not_indian`; `exchange_not_accepted` — a US symbol FMP places outside NASDAQ, NYSE and AMEX; `isin_collision`.

## Acceptance

- `symbol=` directories scanned: **7,246**; with a row: **7,246**; without: **0**.
- Rows: **3,809** — 2,561 with an ISIN (67.2%), 1,248 without.

## Directories per lake root

| Lake root and partition | `symbol=` directories | With a row | Row has ISIN | Row has no ISIN |
|---|---|---|---|---|
| lake | market=NSE | segment=EQ | 3,710 | 3,710 | 2,464 | 1,246 |
| lake | market=NSE | segment=INDICES | 2 | 2 | 0 | 2 |
| lake | market=US | segment=EQ | 97 | 97 | 97 | 0 |
| lake_v2/nse-cal-v1 | market=NSE | segment=EQ | 3,437 | 3,437 | 2,458 | 979 |

## Rows in the table

| Slice | Rows | With ISIN | Without ISIN | Open-ended validity | Gap in years |
|---|---|---|---|---|---|
| market=NSE | segment=EQ | 3,710 | 2,464 (66.4%) | 1,246 | 2,935 | 93 |
| market=NSE | segment=INDICES | 2 | 0 (0.0%) | 2 | 0 | 0 |
| market=US | segment=EQ | 97 | 97 (100.0%) | 0 | 97 | 0 |

## NSE equity symbols without an ISIN

1,246 lake symbols are absent from the current NSE equity master and received no ISIN from FMP either (the reasons are counted in the enrichment section).

- Last seen before the lake's latest year (delisted, renamed or merged): 727. By last year: 2016: 64, 2017: 80, 2018: 112, 2019: 42, 2020: 62, 2021: 60, 2022: 74, 2023: 101, 2024: 63, 2025: 69.
- Still present in the latest year: 519. These are listed on NSE but not in the equity master file (other series or instrument types, or listings newer than the file). First 25: `AASTHA`, `ABGSEC`, `ABSL10BANK`, `ABSLLIQUID`, `ABSLMSCIN`, `ABSLPSE`, `ACGL`, `ADDIND`, `ADVIKCA`, `AEROPLANE`, `AGL`, `AKZOINDIA`, `ALFREDHE`, `ALPHA`, `ALPHAETF`, `ALPINETEX`, `ALPL30IETF`, `ALUFLUOR`, `AMAL`, `AMARJOTHI`, `ANDREWYU`, `ANSALBU`, `AONEGOLD`, `AONELIQUID`, `AONENIFTY`.

## Other findings

- Legacy directory names mapped back to the NSE symbol (13): `ARE_M -> ARE&M`, `COX_KINGS -> COX&KINGS`, `GET_D -> GET&D`, `GMRP_UI -> GMRP&UI`, `GVT_D -> GVT&D`, `IL_FSENGG -> IL&FSENGG`, `IL_FSTRANS -> IL&FSTRANS`, `J_KBANK -> J&KBANK`, `L_TFH -> L&TFH`, `M_M -> M&M`, `M_MFIN -> M&MFIN`, `SURANAT_P -> SURANAT&P`, `S_SPOWER -> S&SPOWER`.
- Legacy directory names left as they are, unconfirmed (1): `ALSTOMT_D`.
- Rows whose years are not contiguous: 93 (a suspension, or a ticker reused by another company — directory names cannot tell which).
- Equity-master symbols with no lake directory (8): `BGLOBAL`, `CLCIND`, `DHARAN`, `KALYANI`, `NEUEON`, `SHAH-RE1`, `SWANDEF`, `VHLTD`.
- ISINs in the master that fail the format or check digit: 0.
- US rows with an asset type from the universe file: 97; without: 0.
- Unexpected entries ignored during the scan: 0.

## Limits of this table

- Validity is exact to the year, not the day (`validity_precision = YEAR`).
- The equity master is one current file with no history: a renamed or delisted symbol cannot be matched to it, and a ticker's earlier owner cannot be told from its current one.
- A row without an ISIN has a symbol-based `instrument_id` (`id_basis = SYMBOL`), which will change if an ISIN is added later.
- A US row keeps venue `US` unless FMP places its symbol on NASDAQ, NYSE or AMEX.
- `sector` and `industry` are FMP's CURRENT classification, captured on `classification_asof`. They are not historical and must not be used as if they were known earlier.
- An ISIN that came from FMP is marked in `sources` (`isin = fmp_profile`); the row's earlier symbol-based id is kept there as `previous_instrument_id`.
- `delisting_date` is empty; no accepted source for it exists yet.

## Inputs

- `reference/symbol_map/equity_l.csv` — rows 2392, SHA-256 `1af850c5527c02e6693251577077ae4f8f230fe0cc2765bc0ab096cf53a94ff1`
- `reference/us_universe.json` — symbols 3, SHA-256 `91673f6ecee49e94a1e5f3d2f5c4ccb75d204c096753a65235e46cae35c17d63`
