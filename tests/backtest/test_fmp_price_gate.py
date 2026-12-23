"""Tests for the E10-S1 US price gate checks (``scripts/backtest/fmp_price_gate.py``).

What is proven, on synthetic series:
    * G1 judges agreement in returns space: a constant level offset passes, a one-day error
      on 2% of days fails, and a cent-rounded low-priced series passes only on the
      rounding-aware rule
    * G2 integrity, G3 bars on closed days, G4 missing sessions, G5 delisted endings each
      flag exactly what they should and apply the declared thresholds
    * the derived calendar marks a date a session when half the listed symbols trade it
    * coverage counts symbols with no bars and the pre-2020 S&P 500 leavers among them
    * the rule is declared with a timestamp and its thresholds are the ones documented

Offline; pandas only. Nothing here reads the lake, the quarantine area or a key.

Run:  python -m pytest tests/backtest/test_fmp_price_gate.py -q
"""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path
import sys

import pytest

pd = pytest.importorskip("pandas")
np = pytest.importorskip("numpy")

_REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_REPO / "services"))
sys.path.insert(1, str(_REPO))
sys.path.insert(2, str(_REPO / "scripts" / "backtest"))

import fmp_price_gate as gate  # noqa: E402


def _days(n: int, start: date = date(2020, 1, 1)) -> list[date]:
    out, d = [], start
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d)
        d += timedelta(days=1)
    return out


def _frame(symbol: str, days: list[date], closes, **extra) -> pd.DataFrame:
    closes = np.asarray(closes, dtype=float)
    return pd.DataFrame({"symbol": symbol, "date": days, "open": closes, "high": closes * 1.01,
                         "low": closes * 0.99, "close": closes, "volume": 100, **extra})


def test_rule_is_declared_with_a_time_and_the_documented_thresholds():
    assert gate.RULE["declared_utc"] == "2026-12-22T16:25:00Z"
    assert gate.RULE["G1"] == {"return_tolerance": 0.001, "symbol_share": 0.99, "rounding_aware_share": 0.999,
                               "min_common_returns": 250}
    assert gate.RULE["G4"]["missing_sessions_max_share"] == 0.005 and gate.RULE["G5"]["min_share"] == 0.9


def test_g1_is_judged_in_returns_space_with_a_rounding_aware_second_rule():
    rng = np.random.default_rng(7)
    days = _days(400)
    path = 100 * np.cumprod(1 + rng.normal(0, 0.01, 400))
    lake = pd.concat([_frame("AAA", days, path, adj_close=path), _frame("BBB", days, path),
                      _frame("CCC", days, path / 40), _frame("DDD", days[:100], path[:100])])
    bad = path.copy()
    bad[::50] *= 1.01  # a 1% error on 2% of days: two returns wrong per error
    fmp = pd.concat([_frame("AAA", days, path * 0.97),            # constant level offset: returns agree
                     _frame("BBB", days, bad),                    # real disagreement
                     _frame("CCC", days, np.round(path / 40, 2)),  # $2.50 stock quoted to the cent
                     _frame("DDD", days[:100], path[:100])])
    res = gate.compare_returns(fmp, lake, fmp_col="close", lake_col="close")
    by = {r["symbol"]: r for r in res["per_symbol"]}
    assert by["AAA"]["pass"] and by["AAA"]["within_10bps"] == 1.0 and by["AAA"]["level_within_0_1pct"] == 0.0
    assert not by["BBB"]["pass"] and not by["BBB"]["pass_rounding_aware"]
    assert not by["CCC"]["pass"] and by["CCC"]["pass_rounding_aware"]
    assert by["DDD"]["judged"] is False and res["symbols_not_judged"] == ["DDD"]
    assert res["symbols_fail"] == ["BBB"] and res["pass"] is False
    assert res["symbols_pass_only_rounding_aware"] == 1
    ok = gate.compare_returns(fmp[fmp["symbol"] != "BBB"], lake, fmp_col="close", lake_col="close")
    assert ok["pass"] is True


def test_g2_integrity_counts_duplicates_non_positive_and_low_high_breaks():
    days = _days(10)
    df = _frame("A", days, [10.0] * 10)
    assert gate.integrity(df)["pass"] is True
    dup = pd.concat([df, df.iloc[[3]]])
    assert gate.integrity(dup)["duplicate_rows"] == 2 and not gate.integrity(dup)["pass"]
    clash = dup.copy()
    clash.iloc[-1, clash.columns.get_loc("close")] = 11.0
    r = gate.integrity(clash)
    assert r["duplicate_symbols"] == ["A"] and r["duplicate_list"][0]["kind"] == "conflicting"
    assert r["duplicate_list"][0]["closes"] == [10.0, 11.0]
    assert gate.integrity(dup)["duplicate_list"][0]["kind"] == "identical"
    zero = df.copy()
    zero.loc[2, "open"] = 0.0
    r = gate.integrity(zero)
    assert r["nonpositive_rows"] == 1 and r["nonpositive_symbols"] == 1 and not r["pass"]
    broken = pd.concat([_frame("B", _days(20_000), [10.0] * 20_000), df])
    broken.iloc[0, broken.columns.get_loc("high")] = 9.0  # high below the close: one break in 20,010 rows
    r = gate.integrity(broken)
    assert r["invalid_ohlc_rows"] == 1 and r["pass"] is True  # below 0.01%
    broken.iloc[1:4, broken.columns.get_loc("high")] = 9.0
    assert gate.integrity(broken)["pass"] is False


def test_g3_lists_bars_on_closed_days_and_g4_counts_missing_sessions():
    sessions = set(_days(300))
    days = sorted(sessions)
    a = _frame("A", [*days, date(2020, 1, 4)], [10.0] * 301)  # one Saturday bar
    b = _frame("B", days[:100] + days[160:], [10.0] * 240)     # a 60-session hole
    df = pd.concat([a, b])
    g3 = gate.calendar_checks(df, sessions)
    assert g3["closed_day_rows"] == 1 and g3["weekend_rows"] == 1 and g3["closed_dates_list"] == ["2020-01-04 (1)"]
    assert g3["pass"] is False  # 1 / 541 rows is above 0.01%
    g4 = gate.missing_sessions(df[df["date"].isin(sessions)], sessions)
    assert g4["expected_symbol_sessions"] == 600 and g4["missing_symbol_sessions"] == 60
    assert g4["pass"] is False and g4["symbols_above_5pct"] == 1
    assert g4["long_runs_examples"] == ["B (60 sessions)"]
    clean = gate.missing_sessions(a[a["date"].isin(sessions)], sessions)
    assert clean["missing_symbol_sessions"] == 0 and clean["pass"] is True


def test_derived_calendar_needs_half_of_the_listed_symbols():
    days = _days(5)
    df = pd.concat([_frame("A", days, [1.0] * 5), _frame("B", days, [1.0] * 5), _frame("C", days, [1.0] * 5)])
    extra = _frame("A", [date(2020, 1, 4)], [1.0])  # one of three symbols on a Saturday
    derived, share = gate.derived_sessions(pd.concat([df, extra]))
    assert set(days) <= derived and date(2020, 1, 4) not in derived
    assert share[date(2020, 1, 4)] == pytest.approx(1 / 3, abs=1e-4)


def test_g5_delisted_names_must_end_at_their_delisting_date():
    df = pd.concat([_frame("OK", _days(50), [1.0] * 50), _frame("EARLY", _days(20), [1.0] * 20),
                    _frame("PAST", _days(50), [1.0] * 50)])
    last = _days(50)[-1]
    delisted = [{"symbol": "OK", "exchange": "NYSE", "delistedDate": (last + timedelta(days=3)).isoformat()},
                {"symbol": "EARLY", "exchange": "NASDAQ", "delistedDate": last.isoformat()},
                {"symbol": "PAST", "exchange": "NYSE", "delistedDate": (last - timedelta(days=30)).isoformat()},
                {"symbol": "NONE", "exchange": "NYSE", "delistedDate": "2019-05-01"},
                {"symbol": "OK.L", "exchange": "LSE", "delistedDate": "2019-05-01"},      # not a US listing
                {"symbol": "NOTOURS", "exchange": "NYSE", "delistedDate": "2019-05-01"}]  # not in the universe
    r = gate.delisted_check(df, delisted, {"OK", "EARLY", "PAST", "NONE", "OK.L"})
    assert (r["universe_symbols_in_delisted_list"], r["with_bars"], r["ending_at_delisting"]) == (4, 3, 1)
    assert (r["ending_early"], r["running_past_delisting"], r["no_bars"]) == (1, 1, 1)
    assert r["pass"] is False
    good = gate.delisted_check(df[df["symbol"] == "OK"], delisted, {"OK"})
    assert good["share"] == 1.0 and good["pass"] is True


def test_coverage_counts_empty_symbols_and_pre_2020_index_leavers():
    history = [{"date": "2015-03-02", "removedTicker": "OLD", "addedTicker": "X"},
               {"date": "2010-01-04", "removedTicker": "BACK", "addedTicker": "Y"},
               {"date": "2018-06-01", "removedTicker": "Z", "addedTicker": "BACK"},     # re-added after removal
               {"date": "2022-01-03", "removedTicker": "RECENT", "addedTicker": "W"}]
    asked = {"AAPL": 5000, "OLD": 0, "BACK": 0, "RECENT": 0}
    r = gate.coverage(asked, ["AAPL", "OLD", "BACK", "RECENT", "NEVER"], history)
    assert (r["with_bars"], r["no_bars"], r["no_bars_left_sp500_before_2020"]) == (1, 4, 1)
    assert r["no_bars_other"] == ["BACK", "NEVER", "RECENT"] and r["not_requested"] == ["NEVER"]


def test_rounding_profile_measures_how_often_cents_matter():
    df = pd.DataFrame({"symbol": "A", "date": _days(4), "close": [0.5, 3.0, 9.99, 50.0]})
    r = gate.rounding_profile(df)
    assert r["rows_by_close_level"] == {"below_1": 1, "1_to_5": 1, "5_to_10": 1, "10_and_above": 1}
    assert r["share_of_bars_where_rounding_alone_can_exceed_10bps"] == 0.75  # 0.01/close > 0.001 below $10
    assert r["closes_with_at_most_two_decimals"] == 1.0


def test_shifted_weeks_finds_weeks_dated_a_day_early():
    good = [date(1974, 1, 1) + timedelta(days=i) for i in range(5)]           # Tue 1 … Sat 5: Tue-Fri real
    shifted = [date(1974, 1, 6) + timedelta(days=i) for i in range(5)]        # Sun 6 … Thu 10: no Friday
    df = pd.concat([_frame(s, [d for d in good if d.weekday() < 5] + shifted, [1.0] * 9) for s in ("A", "B")])
    r = gate.shifted_weeks(df, min_symbols=2)
    assert r["found_after_rule"] is True and r["weeks"] == 1 and r["rows"] == 10 and r["symbols"] == 2
    assert r["ranges_by_week_start"] == ["1974-01-06 … 1974-01-06"]
    assert gate.shifted_weeks(df)["weeks"] == 0  # two symbols are below the listing threshold of 10


def test_row_dict_bytes_measures_the_real_curator_rows():
    assert 200 < gate.row_dict_bytes(2_000) < 5_000
