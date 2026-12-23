# Instrument master — coverage report (story E08-S1)

Build id `4c8ded2a2ffbda52` · schema v1 · builder v1. Built from our own evidence only; no provider data.

## Acceptance

- `symbol=` directories scanned: **7,246**; with a row: **7,246**; without: **0**.
- Rows: **3,809** — 2,384 with an ISIN (62.6%), 1,425 without.

## Directories per lake root

| Lake root and partition | `symbol=` directories | With a row | Row has ISIN | Row has no ISIN |
|---|---|---|---|---|
| lake | market=NSE | segment=EQ | 3,710 | 3,710 | 2,384 | 1,326 |
| lake | market=NSE | segment=INDICES | 2 | 2 | 0 | 2 |
| lake | market=US | segment=EQ | 97 | 97 | 0 | 97 |
| lake_v2/nse-cal-v1 | market=NSE | segment=EQ | 3,437 | 3,437 | 2,378 | 1,059 |

## Rows in the table

| Slice | Rows | With ISIN | Without ISIN | Open-ended validity | Gap in years |
|---|---|---|---|---|---|
| market=NSE | segment=EQ | 3,710 | 2,384 (64.3%) | 1,326 | 2,935 | 93 |
| market=NSE | segment=INDICES | 2 | 0 (0.0%) | 2 | 0 | 0 |
| market=US | segment=EQ | 97 | 0 (0.0%) | 97 | 97 | 0 |

## NSE equity symbols without an ISIN

1,326 lake symbols are absent from the current NSE equity master, so they have no ISIN here.

- Last seen before the lake's latest year (delisted, renamed or merged): 727. By last year: 2016: 64, 2017: 80, 2018: 112, 2019: 42, 2020: 62, 2021: 60, 2022: 74, 2023: 101, 2024: 63, 2025: 69.
- Still present in the latest year: 599. These are listed on NSE but not in the equity master file (other series or instrument types, or listings newer than the file). First 25: `AASTHA`, `ABGSEC`, `ABSL10BANK`, `ABSLBANETF`, `ABSLLIQUID`, `ABSLMSCIN`, `ABSLNN50ET`, `ABSLPSE`, `ACGL`, `ADDIND`, `ADVIKCA`, `AEROPLANE`, `AGL`, `AKZOINDIA`, `ALFREDHE`, `ALPHA`, `ALPHAETF`, `ALPINETEX`, `ALPL30IETF`, `ALUFLUOR`, `AMAL`, `AMARJOTHI`, `ANDREWYU`, `ANNAPURNA`, `ANNU`.

## Other findings

- Legacy directory names mapped back to the NSE symbol (13): `ARE_M -> ARE&M`, `COX_KINGS -> COX&KINGS`, `GET_D -> GET&D`, `GMRP_UI -> GMRP&UI`, `GVT_D -> GVT&D`, `IL_FSENGG -> IL&FSENGG`, `IL_FSTRANS -> IL&FSTRANS`, `J_KBANK -> J&KBANK`, `L_TFH -> L&TFH`, `M_M -> M&M`, `M_MFIN -> M&MFIN`, `SURANAT_P -> SURANAT&P`, `S_SPOWER -> S&SPOWER`.
- Legacy directory names left as they are, unconfirmed (1): `ALSTOMT_D`.
- Rows whose years are not contiguous: 93 (a suspension, or a ticker reused by another company — directory names cannot tell which).
- Equity-master symbols with no lake directory (8): `BGLOBAL`, `CLCIND`, `DHARAN`, `KALYANI`, `NEUEON`, `SHAH-RE1`, `SWANDEF`, `VHLTD`.
- ISINs in the master that fail the format or check digit: 0.
- US rows with an asset type from the universe file: 3; without: 94.
- Unexpected entries ignored during the scan: 0.

## Limits of this table

- Validity is exact to the year, not the day (`validity_precision = YEAR`).
- The equity master is one current file with no history: a renamed or delisted symbol cannot be matched to it, and a ticker's earlier owner cannot be told from its current one.
- A row without an ISIN has a symbol-based `instrument_id` (`id_basis = SYMBOL`), which will change if an ISIN is added later.
- US rows have venue `US`: the exchange is not known from our own files.
- `sector`, `industry` and `delisting_date` are empty by design; no source for them exists yet.

## Inputs

- `reference/symbol_map/equity_l.csv` — rows 2392, SHA-256 `1af850c5527c02e6693251577077ae4f8f230fe0cc2765bc0ab096cf53a94ff1`
- `reference/us_universe.json` — symbols 3, SHA-256 `91673f6ecee49e94a1e5f3d2f5c4ccb75d204c096753a65235e46cae35c17d63`
