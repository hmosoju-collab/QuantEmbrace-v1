# 02 — Existing Data Inventory

Status: discovery finding, 2026-12-21. Sizes are logical sizes read from file metadata; the files themselves were mostly iCloud-evicted at the time, so row-level content was not read except where stated.

## 1. Provider inventory

| Provider | Access | Used for | Trust tier today | Code |
|---|---|---|---|---|
| NSE archives | Public HTTP, browser-session priming | Daily equity Bhavcopy, F&O Bhavcopy, equity master, announcements, results dates | HIGH | `scripts/backtest/download_bhavcopy.py`, `download_fo_bhavcopy.py`, `download_fo_futures.py`, `download_nse_announcements.py`, `fetch_earnings_calendar.py` |
| Zerodha Kite Connect | API key plus daily token | Intraday history, index history, live WebSocket for v1 | HIGH provenance, limited depth | `scripts/backtest/fetch_zerodha_intraday.py`, `fetch_zerodha_indices.py`, `services/data_ingestion/connectors/zerodha_connector.py` |
| Yahoo Finance | Unofficial chart API | US daily bars (primary) | LOW, promoted after validation | `scripts/backtest/download_us_eod.py` |
| Nasdaq website | Unofficial API | US daily bars (verifier) | LOW | same |
| Alpaca | API key | US live ticks for v1 only | n/a | `services/data_ingestion/connectors/alpaca_connector.py` |
| FMP | API key in `.env` (`FMP_PROVIDER_API_KEY`) | Nothing yet. One verification probe run | Not classified | `scripts/backtest/probe_fmp_api.py` |

## 2. Dataset inventory

### Curated (engine-readable)

| Dataset | Path under `backtest-data/` | Coverage | Files / size | Schema notes |
|---|---|---|---|---|
| NSE equity daily, legacy | `lake/ohlcv/market=NSE/segment=EQ/…/interval=1d` | 3,710 symbols, 2016–2026 | part of 22,749 files, 744 MB | Unadjusted OHLCV, `prev_close`, `delivery_qty`, `delivery_pct`, `source`, `trust_level`; `isin` null on 2019+ rows |
| NSE equity daily, corrected | `lake_v2/nse-cal-v1/ohlcv/market=NSE/segment=EQ` | 3,437 symbols, 2019-08-23 to 2026-09-30, 1,729 sessions, 3,177,544 rows | 17,276 files, 326 MB | Same schema. Snapshot `ds-55f743b2f32a4243` |
| NSE equity intraday | `lake/ohlcv/…/interval=1m`, `5m`, `15m` | 46 symbols, about 2022–2024 | within the NSE total | From Zerodha |
| NSE indices | `lake/ohlcv/market=NSE/segment=INDICES` | NIFTY50, INDIAVIX | small | From Zerodha |
| NIFTY options | `lake/options/underlying=NIFTY/date=` | 760 trading days from 2022-06-01 | 760 files, 39 MB | From F&O Bhavcopy |
| NIFTY and BANKNIFTY futures | `lake/futures/underlying=` | Same 760 days | 1,520 files, 9 MB | |
| US equity and ETF daily | `lake/ohlcv/market=US/segment=EQ` | 97 symbols (about 23 ETFs, 75 mega-caps), 2005–2026 | 2,100 files, 48 MB | Split-adjusted close plus `adj_close`. Snapshot `ds-b9b110ac58d57cae` |

### Raw and quarantine

| Dataset | Path | Coverage | Size |
|---|---|---|---|
| Equity Bhavcopy CSV | `raw/bhavcopy/ingest_date=` (5 ingest dates) | 2,562 files, 2016 to 2026-09 | 624 MB |
| US raw responses | `quarantine/us_eod/source=yahoo`, `source=nasdaq` | 195 files | 140 MB |
| NSE announcements | `raw/nse_announcements/ingest=` | 2 batches, September 2026 | 0.3 MB |
| F&O, Zerodha raw | `raw/fo_bhavcopy`, `raw/fo_futures`, `raw/zerodha_*` | manifests only | — |
| FMP probe | `raw/fmp_probe/ingest=20261221T051723Z` | 393 responses | 125 MB |
| Pre-refresh archive | `lake_archive/pre-refresh-20261001` | 2,692 files | 42 MB |

### Reference and governance

| Dataset | Path | Content |
|---|---|---|
| Symbol master | `backtest-data/reference/symbol_map/equity_l.csv` | 2,392 current NSE listings: symbol, name, series, listing date, ISIN, face value |
| US universe | `backtest-data/reference/us_universe.json` | **3 symbols (GLD, SPY, TLT), not 97** — corrected 2026-12-21 (E08-S1): an incremental run on 2026-07-14 overwrote the file with that run's symbols only. The 97 US symbols are in the lake's directory names |
| NSE session calendar v1 | `governance/calendars/nse-session-v1.json` | 2,596 dates: 1,729 confirmed sessions, 803 confirmed non-sessions, 32 unverified, 32 unknown |
| Corporate-action ledger v1 | `governance/corporate_actions/nse-ca-v1.json` | 249 detected events: 228 split-or-bonus, 21 consolidation |
| AI corpus | `backtest-data/ai_corpus/curated/announcements.jsonl` | Screened NSE announcements |
| Experiment registry | `governance/experiment-registry.jsonl` | 2 entries |

### Not present

| Dataset | Status |
|---|---|
| Fundamentals (statements, ratios, estimates) | None. `qe/ai/tools/unavailable.py` reports it as unavailable |
| Sourced corporate actions (dividends, demergers, rights) | None |
| Index membership history | None |
| Results/earnings calendar | Script exists (`fetch_earnings_calendar.py`); no output file on disk |
| Symbol-change and delisting history | None |
| US delisted companies | None (the 75 stocks are current mega-caps) |
| Institutional ownership, insider trades, news sentiment, ESG | None |
| PostgreSQL schemas | None exist; there is no PostgreSQL |

## 3. Consumers

| Consumer | Reads | Pin |
|---|---|---|
| NSE factor books (`qe study`, `qe paper`) | Legacy NSE daily lake | `configs/qe_delivery_book.yaml`, `qe_momentum_book.yaml` |
| US RPLITE book | US daily lake | `configs/qe_us_rplite_book.yaml` |
| `qe.ai` research | Corrected NSE lake, calendar v1, CA ledger v1, AI corpus | `configs/qe_ai_research.yaml`, `qe/ai/tools/datasource.py` |
| Study scripts | Legacy lake, options and futures | `scripts/backtest/run_*.py` |
| LEAN cross-check | Export of the US lake | `scripts/backtest/export_lake_to_lean.py` |
| v1 services | DynamoDB and Kafka only; never the lake | `services/` |

## 4. Canonical OHLCV schema in use

`timestamp` (tz-aware, bar close) · `symbol` · `isin` · `market` · `segment` · `interval` · `open` · `high` · `low` · `close` · `volume` · `prev_close` · `delivery_qty` · `delivery_pct` · `source` · `trust_level`. The US lake adds `adj_close` and leaves the delivery columns null.
