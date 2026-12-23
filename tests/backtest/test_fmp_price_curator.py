"""Tests for the US price curator: FMP ``eod_full`` -> lake_v2/us-fmp-v1 (story E10-S1).

What is proven:
    * the mapping: the US lake's canonical columns, 16:00 New York stamps, ``prev_close`` from
      the previous kept bar, ``adj_close`` null, ``instrument_id`` from the resolver (or null)
    * one file per (symbol, year) under ``ohlcv/market=US/...``, so a build is a qe lake root
    * a bar on a day NYSE was closed is left out, and ``prev_close`` skips it
    * the whole build refuses: wrong symbol, a non-positive price, a ticker that cannot be a
      path part; conflicting bars for one date are all left out, identical ones kept once
    * the registered curator goes through the real gate (refused without approval, built
      with it) and ``qe``'s own reader and panel load the build as a lake root

Offline — a scripted transport and temp directories. Nothing here contacts FMP, reads a
real key, or touches the real lake, quarantine area or registry.

Run:  python -m pytest tests/backtest/test_fmp_price_curator.py -q
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
import hashlib
import json
from pathlib import Path
import sys
from zoneinfo import ZoneInfo

import pytest

_REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_REPO / "services"))
sys.path.insert(1, str(_REPO))

from backtesting.instrument_resolver import InstrumentResolver  # noqa: E402
from backtesting.providers import fmp  # noqa: E402
from backtesting.providers.fmp import curators_prices as cp  # noqa: E402
from backtesting.providers.promote import BUILD_META, PROVENANCE_COLUMNS, verify_build  # noqa: E402
from backtesting.providers.registry import PromotionRefused, RegistryError  # noqa: E402
from backtesting.providers.transport import RawResponse  # noqa: E402
from backtesting.providers.validate import REPORT_JSON, LandedResponse  # noqa: E402

KEY = "PRICE-CURATOR-TEST-KEY-0123456789"
DAY = date(2026, 12, 22)
RETRIEVED = datetime(2026, 12, 22, 16, 0, tzinfo=UTC)
REF = "quarantine/fmp/dataset=eod_full/ingest_date=2026-12-22"
NY = ZoneInfo("America/New_York")
HOLIDAY = date(2020, 1, 20)  # Martin Luther King Jr. Day: NYSE closed
CLOSED = {date(2020, 1, 1), HOLIDAY}


def _weekdays(start: date, end: date) -> list[date]:
    return [start + timedelta(days=i) for i in range((end - start).days + 1) if (start + timedelta(days=i)).weekday() < 5]


def fake_sessions(start: date, end: date) -> set[date]:
    """Weekdays except the holidays these tests use; stands in for the NYSE calendar."""
    return {d for d in _weekdays(start, end) if d not in CLOSED}


def _bar(symbol: str, day: date, close: float) -> dict:
    return {"symbol": symbol, "date": day.isoformat(), "open": close - 0.5, "high": close + 1.0,
            "low": close - 1.0, "close": close, "volume": 1000, "change": 0.1, "changePercent": 0.2, "vwap": close}


def _landed(symbol: str, records: list[dict], n: int = 0) -> LandedResponse:
    request_hash = hashlib.sha256(f"{symbol}-{n}".encode()).hexdigest()
    return LandedResponse(request_hash, {"symbol": symbol, "from": "1950-01-01", "to": DAY.isoformat()},
                          RETRIEVED + timedelta(seconds=n), f"{REF}#{request_hash}", tuple(records))


RESOLVER = InstrumentResolver.from_rows([
    {"instrument_id": "US0378331005@NASDAQ", "provider_symbols": {"fmp": "AAPL"}, "valid_from": "2005-01-01"},
    # a reused ticker: two holders, told apart by date
    {"instrument_id": "OLDCO@NYSE", "provider_symbols": json.dumps({"fmp": "REUSE"}),
     "valid_from": "2000-01-01", "valid_to": "2019-12-31"},
    {"instrument_id": "NEWCO@NYSE", "provider_symbols": {"fmp": "REUSE"}, "valid_from": "2020-01-01"},
], build_id="instr-test")


def _curate(responses: list[LandedResponse], resolver: InstrumentResolver | None = RESOLVER) -> dict:
    return cp.curate_prices(responses, resolver=resolver, sessions=fake_sessions)


# ── the mapping ──────────────────────────────────────────────────────────────
def test_bars_are_mapped_to_the_us_lake_columns_one_file_per_symbol_year():
    days = [date(2019, 12, 30), date(2019, 12, 31), date(2020, 1, 2), date(2020, 1, 3)]
    recs = [_bar("AAPL", d, 70.0 + i) for i, d in enumerate(days)]
    out = _curate([_landed("AAPL", list(reversed(recs)))])  # FMP sends newest first
    assert sorted(out) == [cp.file_path("AAPL", 2019), cp.file_path("AAPL", 2020)]
    assert cp.file_path("AAPL", 2020) == "ohlcv/market=US/segment=EQ/symbol=AAPL/interval=1d/year=2020/part-0.parquet"
    rows = out[cp.file_path("AAPL", 2019)] + out[cp.file_path("AAPL", 2020)]
    assert [r["timestamp"] for r in rows] == [datetime(d.year, d.month, d.day, 16, 0, tzinfo=NY) for d in days]
    assert [r["close"] for r in rows] == [70.0, 71.0, 72.0, 73.0]
    assert [r["prev_close"] for r in rows] == [None, 70.0, 71.0, 72.0]  # continues across the year boundary
    first = rows[0]
    names = [c.name for c in cp.PRICE_COLUMNS]
    assert set(first) == {*names, "raw_ref", "retrieved_at"}
    assert {k: first[k] for k in ("symbol", "isin", "market", "segment", "interval", "adj_close", "volume",
                                  "delivery_qty", "delivery_pct", "source", "trust_level", "instrument_id")} == {
        "symbol": "AAPL", "isin": None, "market": "US", "segment": "EQ", "interval": "1d", "adj_close": None,
        "volume": 1000, "delivery_qty": None, "delivery_pct": None, "source": "fmp", "trust_level": "MEDIUM",
        "instrument_id": "US0378331005@NASDAQ"}
    assert first["raw_ref"].startswith(REF + "#") and first["retrieved_at"] == RETRIEVED
    # same names and order as today's US lake, plus instrument_id; FMP-only fields are not carried
    assert names == ["timestamp", "symbol", "isin", "market", "segment", "interval", "open", "high", "low", "close",
                     "adj_close", "volume", "prev_close", "delivery_qty", "delivery_pct", "source", "trust_level",
                     "instrument_id"]
    assert not {"change", "changePercent", "vwap"} & set(first)


def test_files_are_built_one_at_a_time_on_request():
    recs = [_bar("AAPL", d, 50.0 + i) for i, d in enumerate(_weekdays(date(2018, 12, 24), date(2020, 1, 10)))]
    out = _curate([_landed("AAPL", recs)])
    assert not isinstance(out, dict) and len(out) == 3  # 2018, 2019, 2020: keys known, rows not built yet
    rows_2020 = out[cp.file_path("AAPL", 2020)]  # asked for alone, it still knows the 2019 close before it
    assert rows_2020[0]["prev_close"] == out[cp.file_path("AAPL", 2019)][-1]["close"]
    assert dict(out) == {k: out[k] for k in out}  # the same rows every time a file is built


def test_a_reused_ticker_resolves_by_date_and_no_resolver_leaves_it_null():
    recs = [_bar("REUSE", date(2019, 12, 31), 5.0), _bar("REUSE", date(2020, 1, 2), 6.0)]
    rows = [r for f in _curate([_landed("REUSE", recs)]).values() for r in f]
    assert [r["instrument_id"] for r in rows] == ["OLDCO@NYSE", "NEWCO@NYSE"]
    rows = [r for f in _curate([_landed("REUSE", recs)], resolver=None).values() for r in f]
    assert [r["instrument_id"] for r in rows] == [None, None]
    unknown = [r for f in _curate([_landed("ZZZ", [_bar("ZZZ", date(2020, 1, 2), 5.0)])]).values() for r in f]
    assert unknown[0]["instrument_id"] is None  # never guessed


def test_a_single_strict_row_is_enforced_per_bar_and_bars_it_does_not_cover_are_dropped_and_counted():
    # One DAY-precision row (identity evidence): today's PARA, valid from 2024-03-01. Asked with no
    # date the resolver names it, but a 2010 bar under PARA is NOT that company's: never stamp it.
    resolver = InstrumentResolver.from_rows([
        {"instrument_id": "US:PARA@2024-03-01", "provider_symbols": {"fmp": "PARA"}, "valid_from": "2024-03-01",
         "validity_precision": "DAY"}], build_id="strict-test")
    assert resolver.resolve("PARA") == "US:PARA@2024-03-01" and resolver.resolve("PARA", date(2010, 1, 4)) is None
    recs = [_bar("PARA", d, 10.0 + i) for i, d in enumerate([date(2010, 1, 4), date(2010, 1, 5), date(2024, 3, 1)])]
    out = _curate([_landed("PARA", recs)], resolver=resolver)
    assert sorted(out) == [cp.file_path("PARA", 2024)]  # no 2010 file: nothing of it is stored
    rows = [r for f in out.values() for r in f]
    assert [(r["timestamp"].date(), r["instrument_id"]) for r in rows] == [(date(2024, 3, 1), "US:PARA@2024-03-01")]
    assert rows[0]["prev_close"] is None  # the dropped bars are not a previous close either
    assert out.report["uncovered_bars_dropped"] == 2 and out.report["uncovered_bars_by_symbol"] == {"PARA": 2}
    # a lenient (lake-year / undated) single row still takes every bar, as before
    assert _curate([_landed("AAPL", [_bar("AAPL", date(2001, 1, 2), 10.0)])]).report["uncovered_bars_dropped"] == 0


def test_a_renamed_in_company_keeps_its_pre_rename_bars_but_a_different_earlier_holder_does_not_attach():
    sources_in = json.dumps({"validity_from": "fmp_symbol_changes.new_symbol"})
    resolver = InstrumentResolver.from_rows([
        # Ball Corp renamed BLL -> BALL on 2022-05-10, listed 1972: FMP serves its whole history under BALL
        {"instrument_id": "US0584981064@NYSE", "provider_symbols": {"fmp": "BALL"}, "valid_from": "2022-05-10",
         "validity_precision": "DAY", "listing_date": "1972-07-13", "sources": sources_in},
        # NEWT's holder took the ticker after a DIFFERENT company renamed OUT of it in 2015
        {"instrument_id": "US:NEWT@2015-06-01", "provider_symbols": {"fmp": "NEWT"}, "valid_from": "2015-06-01",
         "validity_precision": "DAY", "listing_date": "1990-01-02",
         "sources": {"validity_from": "fmp_symbol_changes.old_symbol"}}], build_id="rename-test")
    days = [date(2015, 6, 30), date(2022, 6, 30)]
    out = _curate([_landed("BALL", [_bar("BALL", d, 50.0) for d in days]),
                   _landed("NEWT", [_bar("NEWT", d, 9.0) for d in [date(2010, 6, 30), date(2016, 6, 30)]], 1)],
                  resolver=resolver)
    ball = [r["instrument_id"] for f, rows in out.items() if "symbol=BALL" in f for r in rows]
    assert ball == ["US0584981064@NYSE", "US0584981064@NYSE"]
    newt = [(r["timestamp"].date(), r["instrument_id"]) for f, rows in out.items() if "symbol=NEWT" in f for r in rows]
    assert newt == [(date(2016, 6, 30), "US:NEWT@2015-06-01")]  # the other company's 2010 bar is not stored
    assert out.report["uncovered_bars_by_symbol"] == {"NEWT": 1}


def test_bars_on_days_nyse_was_closed_are_left_out_and_prev_close_skips_them():
    days = [date(2020, 1, 17), HOLIDAY, date(2020, 1, 21), date(2020, 1, 25)]  # Fri, holiday, Tue, Saturday
    out = _curate([_landed("MSFT", [_bar("MSFT", d, 100.0 + i) for i, d in enumerate(days)])])
    rows = out[cp.file_path("MSFT", 2020)]
    assert [r["timestamp"].date() for r in rows] == [date(2020, 1, 17), date(2020, 1, 21)]
    assert rows[1]["prev_close"] == 100.0  # the Friday close, not the holiday bar's


def test_a_symbol_fmp_dates_a_day_early_in_1974_or_1975_loses_that_window_only():
    # IBM: 1974 window dated a day early (a Sunday bar, no Friday); its 1975 window is dated correctly
    days = [date(1974, 1, 3), date(1974, 1, 4), date(1974, 1, 6), date(1974, 1, 7), date(1974, 4, 26),
            date(1974, 4, 29), date(1975, 2, 21), date(1975, 2, 24), date(1975, 4, 28)]
    out = _curate([_landed("IBM", [_bar("IBM", d, 300.0 + i) for i, d in enumerate(days)]),
                   _landed("KO", [_bar("KO", d, 40.0) for d in (date(1974, 1, 7), date(1974, 1, 11))], 1)])
    kept = [r["timestamp"].date() for f in out.values() for r in f if r["symbol"] == "IBM"]
    assert kept == [date(1974, 1, 3), date(1974, 1, 4), date(1974, 4, 29), date(1975, 2, 21), date(1975, 2, 24),
                    date(1975, 4, 28)]
    ko = [r["timestamp"].date() for f in out.values() for r in f if r["symbol"] == "KO"]
    assert ko == [date(1974, 1, 7), date(1974, 1, 11)]  # no Sunday bar: dated correctly, kept
    assert cp.in_shifted_window(date(1974, 1, 6)) and cp.in_shifted_window(date(1975, 4, 26))
    assert not cp.in_shifted_window(date(1974, 4, 28)) and not cp.in_shifted_window(date(1975, 2, 22))


def test_windows_of_one_symbol_are_joined_and_an_empty_symbol_gives_no_file():
    older = [_bar("IBM", d, 10.0) for d in _weekdays(date(2020, 1, 6), date(2020, 1, 10))]
    newer = [_bar("IBM", d, 11.0) for d in _weekdays(date(2020, 1, 13), date(2020, 1, 17))]
    out = _curate([_landed("IBM", newer, 0), _landed("IBM", older, 1), _landed("GONE", [], 2)])
    assert list(out) == [cp.file_path("IBM", 2020)]
    rows = out[cp.file_path("IBM", 2020)]
    assert len(rows) == 10 and rows[5]["prev_close"] == 10.0
    assert rows[0]["raw_ref"] != rows[-1]["raw_ref"]  # each row cites its own response
    assert _curate([_landed("GONE", [])]) == {}


@pytest.mark.parametrize(("records", "asked", "match"), [
    ([_bar("MSFT", date(2020, 1, 2), 5.0)], "AAPL", "returned for a request for 'AAPL'"),
    ([_bar("AAPL", date(2020, 1, 2), 5.0) | {"close": 0}], "AAPL", "close=0 is not a positive number"),
    ([_bar("AAPL", date(2020, 1, 2), 5.0) | {"open": None}], "AAPL", "open=None"),
    ([_bar("AAPL", date(2020, 1, 2), 5.0) | {"volume": -5}], "AAPL", "volume=-5"),
    ([_bar("AAPL", date(2020, 1, 2), 5.0) | {"date": "Jan 2"}], "AAPL", "is not a date"),
    ([_bar("../X", date(2020, 1, 2), 5.0)], "../X", "cannot be a lake path part"),
])
def test_a_bad_record_refuses_the_whole_build(records, asked, match):
    with pytest.raises(PromotionRefused, match=match):
        _curate([_landed(asked, records)])


def test_conflicting_bars_for_one_date_are_all_left_out_and_identical_ones_kept_once():
    days = _weekdays(date(2025, 1, 6), date(2025, 1, 10))
    recs = [_bar("CLL", d, 1700.0 + i) for i, d in enumerate(days)]
    recs.append(_bar("CLL", days[1], 1711.86))           # a second, different bar for 2025-01-07
    recs.append(dict(recs[2]))                            # an identical second bar for 2025-01-08
    recs.append(_bar("CLL", date(2025, 1, 12), 1704.0) | {"volume": 0})  # zero-volume Sunday bar
    out = _curate([_landed("CLL", recs)])
    rows = out[cp.file_path("CLL", 2025)]
    assert [r["timestamp"].date() for r in rows] == [days[0], days[2], days[3], days[4]]  # 01-07 gone entirely
    assert rows[1]["prev_close"] == 1700.0  # the dropped date is not used as a previous close either
    assert out.report["conflicting_duplicates_dropped"] == ["CLL 2025-01-07 (2 bars)"]
    assert out.report["identical_duplicates_kept_once"] == ["CLL 2025-01-08 (2 bars)"]
    assert out.report["closed_day_zero_volume_bars"] == ["CLL 2025-01-12"]
    assert out.report["closed_day_bars_dropped"] == 1


def test_curators_registers_eod_full_under_the_new_root_and_names_the_identity_build():
    registry = cp.curators(RESOLVER, sessions=fake_sessions)
    assert list(registry) == ["eod_full"]
    curator = registry["eod_full"]
    curator.check()
    assert (curator.dataset, curator.lake, curator.table, curator.schema_version) == \
        ("eod_full", "lake_v2/us-fmp-v1", "builds", 1)
    assert curator.version == "4+resolver=2+instruments=instr-test"
    assert cp.curators(None)["eod_full"].version == "4"
    assert "eod_full" in fmp.load_fmp_catalog()


def test_xnys_sessions_knows_nyse_holidays():
    pytest.importorskip("exchange_calendars")
    days = cp.xnys_sessions(date(2024, 7, 1), date(2024, 7, 8))
    assert date(2024, 7, 4) not in days and date(2024, 7, 5) in days and date(2024, 7, 6) not in days
    assert date(1962, 1, 2) in cp.xnys_sessions(date(1962, 1, 1), date(1962, 1, 5))  # IBM's first FMP bar


# ── through the real gate, read back by qe ───────────────────────────────────
SERIES = {"AAPL": _weekdays(date(2019, 12, 2), date(2020, 2, 28)),
          "SPY": _weekdays(date(2019, 12, 2), date(2020, 2, 28))}


class FakeEod:
    """A scripted ``historical-price-eod/full``: newest first, within the requested window."""
    auth = "header"

    def get(self, path, params, cap):
        assert path == "historical-price-eod/full"
        lo, hi = date.fromisoformat(params["from"]), date.fromisoformat(params["to"])
        days = sorted((d for d in SERIES.get(params["symbol"], []) if lo <= d <= hi), reverse=True)
        base = 300.0 if params["symbol"] == "SPY" else 70.0
        rows = [_bar(params["symbol"], d, base + (d - date(2019, 12, 1)).days / 10) for d in days]
        raw = json.dumps(rows).encode()
        return RawResponse(200, {}, raw, len(raw) // 5, False, 0.0)


class Env:
    def __init__(self, tmp_path: Path):
        self.tmp, self.data = tmp_path, tmp_path / "data"
        self.registry = tmp_path / "governance" / "fmp-datasets.toml"

    def adapter(self) -> fmp.FmpAdapter:
        return fmp.FmpAdapter(landing_root=self.data / "quarantine" / "fmp", data_root=self.data,
                              registry_path=self.registry, ledger_path=self.tmp / "governance" / "usage.jsonl",
                              transport=FakeEod(), secret_for_redaction=KEY, pace_s=0.0, sleep=lambda _s: None,
                              curators=cp.curators(RESOLVER, sessions=fake_sessions))

    def approve(self, report: dict) -> None:
        self.registry.parent.mkdir(parents=True, exist_ok=True)
        self.registry.write_text("\n".join([
            'schema_version = 1\nprovider = "fmp"\n', "[datasets.eod_full]", 'trust_state = "PROMOTED"',
            "backtest_eligible = true", 'eligibility_note = ""',
            f'gate_report = "{report["ingest"]}/{REPORT_JSON}"', f'gate_report_sha256 = "{report["report_sha256"]}"',
            'approved_by = "Test Operator"', "approved_on = 2026-12-22"]) + "\n")


def test_promoted_build_is_a_qe_lake_root(tmp_path):
    pytest.importorskip("pyarrow")
    pd = pytest.importorskip("pandas")
    from qe.data.lake import OhlcvLake
    from qe.data.panel import load_panel

    env = Env(tmp_path)
    adapter = env.adapter()
    ingest_dir = adapter.ingest_dir("eod_full", DAY)
    adapter.fetch(adapter.plan("eod_full", {"sets": {"symbol": ["AAPL", "SPY", "GONE"]}}), ingest_dir)
    report = adapter.validate("eod_full", ingest_dir)
    assert report["verdict"] == "PASS", report["findings"]
    with pytest.raises(RegistryError):
        env.adapter().promote("eod_full", ingest_dir)
    assert not (env.data / "lake_v2").exists()

    env.approve(report)
    build = env.adapter().promote("eod_full", ingest_dir)
    root = Path(build["build_dir"])
    assert root.parent == env.data / "lake_v2" / "us-fmp-v1" / "builds" and root.name == f"build={build['build_id']}"
    assert cp.engine_root(build) == str(root) and verify_build(root) == []
    files = sorted(str(p.relative_to(root)) for p in root.rglob("*.parquet"))
    assert files == [cp.file_path(s, y) for s in ("AAPL", "SPY") for y in (2019, 2020)]
    assert sorted(p.name for p in root.iterdir()) == [BUILD_META, "ohlcv"]
    expected_rows = sum(len([d for d in v if d not in CLOSED]) for v in SERIES.values())
    assert build["rows"] == expected_rows

    lake = OhlcvLake(root)  # qe's own reader, pointed at the build directory
    bars = lake.load_bars(["AAPL", "SPY"], date(2020, 1, 1), date(2020, 1, 31), market="US")
    assert set(bars["symbol"]) == {"AAPL", "SPY"}
    ny_dates = bars["timestamp"].dt.tz_convert("America/New_York").dt.date
    assert HOLIDAY not in set(ny_dates) and date(2020, 1, 21) in set(ny_dates)
    assert set(bars["source"]) == {"fmp"} and bars["adj_close"].isna().all()
    assert {c.name for c in PROVENANCE_COLUMNS} <= set(bars.columns)
    files = lake.resolve_files(["AAPL", "SPY"], date(2020, 1, 1), date(2020, 2, 28), market="US")
    panel = load_panel(files, date(2020, 1, 1), date(2020, 2, 28), tz="America/New_York")
    assert list(panel.close.columns) == ["AAPL", "SPY"]
    assert panel.close.index[0] == pd.Timestamp("2020-01-02", tz="America/New_York")
    assert panel.close.loc[pd.Timestamp("2020-01-02", tz="America/New_York"), "AAPL"] == pytest.approx(73.2)
    again = env.adapter().promote("eod_full", ingest_dir)
    assert again["already_existed"] is True and again["build_id"] == build["build_id"]
