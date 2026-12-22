"""Tests for the point-in-time rules (stories E15-S1, E15-S2; docs/fmp/11 §4, §5, §8).

What is proven:
    * FILED = open of the first session after the filing date; filing date equal to period end is
      never FILED; a filing date after our retrieval is not believed; NSE rows are never FILED
    * ANNOUNCED, FIRST_SEEN (inside and outside the reporting window) and ESTIMATED (per market
      and frequency lag), and NONE without a period end
    * session opens: US 09:30 New York (both DST states), NSE 09:15 Kolkata, as UTC
    * weekday sessions skip weekends; calendar sessions skip confirmed holidays and fall back to
      the weekday rule for dates the calendar has not confirmed; the repository's NSE calendar loads
    * no derived available_at is ever on or before period_end (property over many dates), and the
      row rule rejects one that is
    * values_hash: stable under key order and int/float spelling; changes with a number or the
      currency; ignores text in extra
    * revision numbering: repeats dropped, A→B→A is three versions, later revisions floored at
      their own first-seen session; pick_as_of picks the highest available permitted revision

Offline. Run:  python -m pytest tests/backtest/test_pit.py -q
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
import json
from pathlib import Path
import sys
from types import SimpleNamespace

import pytest

_REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_REPO / "services"))
sys.path.insert(1, str(_REPO))

from backtesting import pit  # noqa: E402
from backtesting.reference_tables import CORE_LINE_ITEMS  # noqa: E402

WD = pit.WeekdaySessions()
SEEN = datetime(2026, 12, 22, 16, 0, tzinfo=UTC)


def derive(**kw):
    kw.setdefault("market", "US")
    kw.setdefault("freq", "quarter")
    kw.setdefault("first_seen_at", SEEN)
    return pit.derive_available_at(sessions=WD, **kw)


# ── session opens ────────────────────────────────────────────────────────────
def test_session_open_times_in_utc():
    assert pit.session_open("US", date(2026, 1, 5)) == datetime(2026, 1, 5, 14, 30, tzinfo=UTC)  # EST
    assert pit.session_open("US", date(2026, 7, 6)) == datetime(2026, 7, 6, 13, 30, tzinfo=UTC)  # EDT
    assert pit.session_open("NSE", date(2026, 7, 6)) == datetime(2026, 7, 6, 3, 45, tzinfo=UTC)


def test_unknown_market_or_freq_or_naive_time_refused():
    with pytest.raises(pit.PitError):
        pit.session_open("LSE", date(2026, 1, 5))
    with pytest.raises(pit.PitError):
        derive(freq="monthly", period_end=date(2026, 1, 31))
    with pytest.raises(pit.PitError):
        pit.local_date("US", datetime(2026, 1, 5, 12, 0))


def test_weekday_sessions_skip_weekends():
    assert WD.next_after(date(2026, 1, 2)) == date(2026, 1, 5)  # Friday -> Monday
    assert WD.next_after(date(2026, 1, 3)) == date(2026, 1, 5)  # Saturday -> Monday
    assert WD.next_after(date(2026, 1, 5)) == date(2026, 1, 6)


def _info(status: str, is_session: bool) -> SimpleNamespace:
    return SimpleNamespace(status=status, is_session=is_session)


class FakeCalendar:
    def __init__(self, entries):
        self.entries = entries

    def session_info(self, d):
        return self.entries.get(d, _info("UNKNOWN", False))


def test_calendar_sessions_skip_holidays_and_fall_back_to_weekdays():
    cal = pit.CalendarSessions(FakeCalendar({
        date(2026, 1, 26): _info("CONFIRMED", False),  # Republic Day
        date(2026, 1, 27): _info("CONFIRMED", True),
        date(2026, 2, 1): _info("CONFIRMED", True),  # a Sunday special session (budget day)
    }), name="fake")
    assert cal.next_after(date(2026, 1, 23)) == date(2026, 1, 27)  # Fri -> skips Sat/Sun (unknown) and holiday
    assert cal.next_after(date(2026, 1, 31)) == date(2026, 2, 1)  # the special session counts
    assert cal.next_after(date(2026, 3, 1)) == date(2026, 3, 2)  # outside coverage: weekday rule


def test_repository_nse_calendar_loads_and_answers():
    sessions = pit.nse_calendar_sessions(_REPO)
    assert sessions.name.startswith("nse-session-v1:")
    nxt = sessions.next_after(date(2025, 8, 14))  # Aug 15 is Independence Day, a holiday
    assert nxt == date(2025, 8, 18)


# ── rules ────────────────────────────────────────────────────────────────────
def test_filed_is_next_session_after_filing_date():
    # IBM Q3 2026 in the probe: accepted 2026-10-21 18:15 (no zone), filed 2026-10-22 (Thursday)
    a = derive(period_end=date(2026, 9, 30), filing_date=date(2026, 10, 22))
    assert a.quality == pit.FILED
    assert a.available_at == pit.session_open("US", date(2026, 10, 23))
    friday = derive(period_end=date(2026, 9, 30), filing_date=date(2026, 10, 23))
    assert friday.available_at == pit.session_open("US", date(2026, 10, 26))


def test_filing_date_equal_to_period_end_is_never_filed():
    a = derive(period_end=date(1990, 9, 30), filing_date=date(1990, 9, 30))
    assert a.quality == pit.ESTIMATED  # first seen 2026: far outside the reporting window
    assert a.basis == date(1990, 9, 30) + timedelta(days=60)
    assert "filing date not after period end" in a.note


def test_filing_date_after_our_retrieval_is_not_believed():
    a = derive(period_end=date(2026, 9, 30), filing_date=date(2027, 1, 5))
    assert a.quality == pit.FIRST_SEEN
    assert "after our retrieval" in a.note


def test_nse_rows_are_never_filed():
    a = derive(market="NSE", period_end=date(2026, 9, 30), filing_date=date(2026, 11, 1))
    assert a.quality == pit.FIRST_SEEN  # 83 days: inside the 120-day quarter window


def test_announced_and_its_guards():
    a = derive(market="NSE", period_end=date(2026, 9, 30), announcement_date=date(2026, 10, 30))  # a Friday
    assert a.quality == pit.ANNOUNCED
    assert a.available_at == pit.session_open("NSE", date(2026, 11, 2))
    before = derive(market="NSE", period_end=date(2026, 9, 30), announcement_date=date(2026, 9, 30))
    assert before.quality == pit.FIRST_SEEN
    after_seen = derive(market="NSE", period_end=date(2026, 9, 30), announcement_date=date(2027, 1, 2))
    assert after_seen.quality == pit.FIRST_SEEN


@pytest.mark.parametrize("market,freq,inside,outside", [
    ("NSE", "quarter", 120, 121), ("NSE", "annual", 180, 181), ("US", "quarter", 120, 121), ("US", "annual", 180, 181),
])
def test_first_seen_window(market, freq, inside, outside):
    pe = date(2026, 3, 31)
    seen_in = datetime.combine(pe + timedelta(days=inside), datetime.min.time(), tzinfo=UTC) + timedelta(hours=12)
    seen_out = datetime.combine(pe + timedelta(days=outside), datetime.min.time(), tzinfo=UTC) + timedelta(hours=12)
    assert derive(market=market, freq=freq, period_end=pe, first_seen_at=seen_in).quality == pit.FIRST_SEEN
    estimated = derive(market=market, freq=freq, period_end=pe, first_seen_at=seen_out)
    assert estimated.quality == pit.ESTIMATED
    assert estimated.basis == pe + timedelta(days=pit.ESTIMATED_LAG_DAYS[(market, freq)])


def test_first_seen_on_period_end_is_not_first_seen():
    pe = date(2026, 12, 22)
    assert derive(period_end=pe, first_seen_at=SEEN).quality == pit.ESTIMATED


def test_none_without_period_end():
    a = derive(period_end=None)
    assert (a.available_at, a.quality) == (None, pit.NONE)


def test_never_on_or_before_period_end_property():
    """Every rule, every weekday/weekend, both markets and frequencies: available_at's date > period_end."""
    start = date(2019, 12, 25)
    for offset in range(0, 400, 3):
        pe = start + timedelta(days=offset)
        for market in ("US", "NSE"):
            for freq in ("annual", "quarter"):
                for filing in (pe, pe + timedelta(days=1), pe + timedelta(days=45), None):
                    for seen_days in (0, 1, 30, 200, 5000):
                        seen = datetime.combine(pe + timedelta(days=seen_days), datetime.min.time(), tzinfo=UTC)
                        a = pit.derive_available_at(market=market, freq=freq, period_end=pe, filing_date=filing,
                                                    announcement_date=filing, first_seen_at=seen, sessions=WD)
                        row = {"available_at": a.available_at, "period_end": pe}
                        assert a.available_at is not None
                        assert pit.local_date(market, a.available_at) > pe
                        assert pit.available_after_period_end_problem(row) is None


def test_row_rule_rejects_available_at_on_period_end():
    row = {"available_at": datetime(2026, 9, 30, 13, 30, tzinfo=UTC), "period_end": date(2026, 9, 30)}
    assert "not after period_end" in pit.available_after_period_end_problem(row)
    assert pit.available_after_period_end_problem({"available_at": None, "period_end": date(2026, 9, 30)}) is None


def test_freq_of_period():
    assert pit.freq_of_period("FY") == "annual"
    assert pit.freq_of_period("q3") == "quarter"
    with pytest.raises(pit.PitError):
        pit.freq_of_period("H1")


def test_eligibility_default_and_opt_in():
    assert pit.is_eligible(pit.FILED) and pit.is_eligible(pit.FIRST_SEEN) and pit.is_eligible(pit.ANNOUNCED)
    assert not pit.is_eligible(pit.ESTIMATED)
    assert pit.is_eligible(pit.ESTIMATED, opt_in={pit.ESTIMATED})


# ── values_hash ──────────────────────────────────────────────────────────────
def _row(**kw):
    row = dict.fromkeys(CORE_LINE_ITEMS)
    row.update({"revenue": 100.0, "net_income": 10.0, "reported_currency": "USD",
                "extra": json.dumps({"costOfRevenue": 60, "cik": "0000320193", "eps": 1.5})})
    row.update(kw)
    return row


def test_values_hash_is_canonical():
    base = pit.values_hash(_row(), CORE_LINE_ITEMS)
    assert base.startswith("vh1:")
    assert pit.values_hash(_row(revenue=100), CORE_LINE_ITEMS) == base  # int vs float
    assert pit.values_hash(_row(extra=json.dumps({"eps": 1.5, "costOfRevenue": 60.0, "cik": "0000320193"})),
                           CORE_LINE_ITEMS) == base  # key order and spelling
    assert pit.values_hash(_row(extra=json.dumps({"costOfRevenue": 60, "cik": "other", "eps": 1.5})),
                           CORE_LINE_ITEMS) == base  # text is not hashed
    assert pit.values_hash(_row(revenue=101.0), CORE_LINE_ITEMS) != base
    assert pit.values_hash(_row(reported_currency="EUR"), CORE_LINE_ITEMS) != base
    assert pit.values_hash(_row(extra=json.dumps({"costOfRevenue": 61, "eps": 1.5})), CORE_LINE_ITEMS) != base


# ── revisions ────────────────────────────────────────────────────────────────
def _obs(seen: datetime, h: str, source: str, available_at: datetime, quality: str = pit.FILED) -> pit.Observation:
    return pit.Observation(seen, h, source, {"available_at": available_at, "available_at_quality": quality, "h": h})


def test_number_revisions_drops_repeats_and_floors_later_revisions():
    filed_at = pit.session_open("US", date(2020, 2, 3))
    first, second, third, fourth = (datetime(2026, 12, 22, 16, tzinfo=UTC), datetime(2027, 1, 20, 16, tzinfo=UTC),
                                    datetime(2027, 2, 20, 16, tzinfo=UTC), datetime(2027, 3, 20, 16, tzinfo=UTC))
    versions = pit.number_revisions([
        _obs(third, "A", "b3", filed_at), _obs(first, "A", "b1", filed_at), _obs(second, "A", "b2", filed_at),
        _obs(fourth, "B", "b4", filed_at),
    ], market="US", sessions=WD)
    assert [(v.revision, v.values_hash, v.source) for v in versions] == [(0, "A", "b1"), (1, "B", "b4")]
    assert versions[0].available_at == filed_at and versions[0].quality == pit.FILED
    assert versions[1].available_at == pit.session_open("US", date(2027, 3, 22))  # Sat 20 Mar -> Mon 22
    assert versions[1].quality == pit.FIRST_SEEN


def test_value_that_changes_back_is_three_versions():
    at = pit.session_open("US", date(2020, 2, 3))
    seen = [datetime(2027, m, 1, 16, tzinfo=UTC) for m in (1, 2, 3)]
    versions = pit.number_revisions([_obs(seen[0], "A", "x", at), _obs(seen[1], "B", "y", at),
                                     _obs(seen[2], "A", "z", at)], market="US", sessions=WD)
    assert [v.values_hash for v in versions] == ["A", "B", "A"]


def test_pick_as_of():
    at = pit.session_open("US", date(2020, 2, 3))
    versions = pit.number_revisions([_obs(datetime(2026, 12, 22, 16, tzinfo=UTC), "A", "b1", at),
                                     _obs(datetime(2027, 1, 20, 16, tzinfo=UTC), "B", "b2", at)],
                                    market="US", sessions=WD)
    assert pit.pick_as_of(versions, pit.session_open("US", date(2020, 1, 31))) is None
    assert pit.pick_as_of(versions, pit.session_open("US", date(2020, 2, 3))).revision == 0
    assert pit.pick_as_of(versions, pit.session_open("US", date(2027, 1, 21))).revision == 1
    assert pit.pick_as_of(versions, pit.session_open("US", date(2027, 1, 21)),
                          allowed=lambda v: v.revision == 0).revision == 0
