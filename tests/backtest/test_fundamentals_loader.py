"""Tests for the point-in-time fundamentals loader, revisions, the re-pull comparison and the
NSE announcement join (stories E11-S2, E15-S2, E11-S4; acceptance criteria of docs/fmp/11 §8).

What is proven:
    * doc 11 §8: a synthetic history with a LATE filing and a RESTATEMENT returns the right version
      on each date — nothing before the filing's next session, the original until the restatement
      is first seen, the restatement from the session after it was first seen
    * doc 11 §8: no served row has available_at on or before period_end
    * doc 11 §8: reading ESTIMATED rows without the opt-in fails at load; with the opt-in they are
      served; skip_ineligible serves the older permitted version or nothing, and counts it
    * a research-only (or unapproved) build is refused without OptIn(research_only=True); every
      opt-in needs a reason and is in provenance()
    * a build is verified once when opened, not per file; a tampered build is refused; a build of
      another table or schema version is refused
    * NSE announcement dates: parsing of real NSE text forms, exclusions, earliest-wins, month-end
      check; the loader upgrades FIRST_SEEN / ESTIMATED NSE rows to ANNOUNCED, never US rows, never
      with an announcement after our retrieval
    * the re-pull comparison classifies unchanged, values changed, field set changed, metadata
      changed and one-sided periods, through the CLI too

Offline; every build lives under pytest's tmp_path.

Run:  python -m pytest tests/backtest/test_fundamentals_loader.py -q
"""

from __future__ import annotations

from datetime import UTC, date, datetime
import hashlib
import json
from pathlib import Path
import sys

import pytest

pytest.importorskip("pyarrow")

_REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_REPO / "services"))
sys.path.insert(1, str(_REPO))
sys.path.insert(2, str(_REPO / "scripts" / "backtest"))

from backtesting import announcement_dates as ad  # noqa: E402
from backtesting import fundamentals_loader as fl  # noqa: E402
from backtesting import pit  # noqa: E402
from backtesting.instrument_resolver import InstrumentResolver  # noqa: E402
from backtesting.providers.fmp import curators_fundamentals as cf  # noqa: E402
from backtesting.providers.validate import LandedResponse  # noqa: E402
import compare_fundamentals_pulls as cli  # noqa: E402

AAPL, RELIANCE = "US0378331005@NASDAQ", "INE002A01018@NSE"
RESOLVER = InstrumentResolver.from_rows([
    {"instrument_id": AAPL, "provider_symbols": {"fmp": "AAPL"}},
    {"instrument_id": RELIANCE, "provider_symbols": {"fmp": "RELIANCE.NS"}},
], build_id="inst-test")
WD = pit.WeekdaySessions()
APPROVED = {"trust_state": "PROMOTED", "backtest_eligible": True}
RESEARCH = {"trust_state": "RESEARCH_ONLY", "backtest_eligible": False}
FIRST_PULL = datetime(2026, 12, 22, 16, 5, tzinfo=UTC)
REPULL = datetime(2027, 1, 20, 16, 5, tzinfo=UTC)  # a Wednesday


def stmt(symbol: str, period_end: str, filing: str, period: str, fy: str, *, net=100, revenue=1000,
         currency="USD", **more) -> dict:
    return {"date": period_end, "symbol": symbol, "reportedCurrency": currency, "cik": "1",
            "filingDate": filing, "acceptedDate": f"{filing} 16:05:00", "fiscalYear": fy, "period": period,
            "revenue": revenue, "netIncome": net, "epsDiluted": 1.0, **more}


def make_build(root: Path, build_id: str, dataset: str, records_by_symbol: dict[str, list[dict]], *,
               retrieved: datetime, period: str = "quarter", approval=APPROVED) -> Path:
    responses = []
    for symbol, records in records_by_symbol.items():
        h = hashlib.sha256(f"{build_id}:{symbol}".encode()).hexdigest()
        responses.append(LandedResponse(h, {"symbol": symbol, "period": period}, retrieved,
                                        f"quarantine/fmp/dataset={dataset}/ingest_date={retrieved.date()}#{h}",
                                        tuple(records)))
    files, _ = cf.map_dataset(dataset, responses, RESOLVER, sessions=WD)
    return fl.write_preview_build(root / f"dataset={dataset}", dataset=dataset, build_id=build_id, rows_by_file=files,
                                  created_utc=retrieved.isoformat(), approval=approval)


@pytest.fixture
def history(tmp_path):
    """AAPL quarterly. Q1 2020 filed LATE (2020-07-24, a Friday) and RESTATED in the re-pull;
    Q2 2020 unchanged; FY-style old period with filing == period end (ESTIMATED)."""
    first = make_build(tmp_path, "b1", "income_statement", {"AAPL": [
        stmt("AAPL", "2020-03-28", "2020-07-24", "Q2", "2020", net=100),
        stmt("AAPL", "2020-06-27", "2020-07-31", "Q3", "2020", net=200),
        stmt("AAPL", "1990-03-31", "1990-03-31", "Q2", "1990", net=5),
    ]}, retrieved=FIRST_PULL)
    second = make_build(tmp_path, "b2", "income_statement", {"AAPL": [
        stmt("AAPL", "2020-03-28", "2020-07-24", "Q2", "2020", net=90),  # restated
        stmt("AAPL", "2020-06-27", "2020-07-31", "Q3", "2020", net=200),
        stmt("AAPL", "1990-03-31", "1990-03-31", "Q2", "1990", net=5),
    ]}, retrieved=REPULL)
    return first, second


def q2(rows):
    return [r for r in rows if r["period_end"] == date(2020, 3, 28)]


# ── doc 11 §8 ────────────────────────────────────────────────────────────────
def test_late_filing_and_restatement_give_the_right_version_on_each_date(history):
    loader = fl.FundamentalsLoader(list(history), opt_in=fl.OptIn(skip_ineligible=True, reason="1990 row estimated"))

    def at(day):
        return q2(loader.as_of("US", "income", "quarter", "AAPL", day))

    assert at(date(2020, 5, 1)) == []  # the usual reporting date: the late filing is not yet public
    assert at(date(2020, 7, 24)) == []  # filed this day: usable from the next session
    first = at(date(2020, 7, 27))[0]
    assert (first["revision"], first["net_income"], first["available_at_quality"]) == (0, 100.0, "FILED")
    assert first["available_at"] == pit.session_open("US", date(2020, 7, 27))
    assert at(date(2027, 1, 20))[0]["net_income"] == 100.0  # restatement first seen this day, after the open
    late = at(date(2027, 1, 21))[0]
    assert (late["revision"], late["net_income"], late["available_at_quality"], late["observed_in"]) == (
        1, 90.0, "FIRST_SEEN", "b2")
    assert late["available_at"] == pit.session_open("US", date(2027, 1, 21))
    unchanged = [r for r in loader.as_of("US", "income", "quarter", "AAPL", date(2027, 6, 1))
                 if r["period_end"] == date(2020, 6, 27)]
    assert [(r["revision"], r["observed_in"]) for r in unchanged] == [(0, "b1")]  # the repeat was dropped


def test_no_served_row_is_available_on_or_before_period_end(history):
    loader = fl.FundamentalsLoader(list(history), opt_in=fl.OptIn(qualities=frozenset({"ESTIMATED"}),
                                                                   reason="property check"))
    for day in (date(1990, 6, 1), date(2000, 1, 3), date(2020, 7, 27), date(2027, 2, 1)):
        for row in loader.as_of("US", "income", "quarter", "AAPL", day):
            assert pit.local_date("US", row["available_at"]) > row["period_end"]
            assert row["available_at"] <= pit.session_open("US", day)


def test_estimated_rows_without_opt_in_fail_at_load(history):
    loader = fl.FundamentalsLoader(list(history))
    with pytest.raises(fl.IneligibleData, match="ESTIMATED"):
        loader.as_of("US", "income", "quarter", "AAPL", date(2000, 1, 3))
    assert loader.refusals == {"ESTIMATED": 1}
    opted = fl.FundamentalsLoader(list(history), opt_in=fl.OptIn(qualities=frozenset({"ESTIMATED"}),
                                                                  reason="study of 1990s data"))
    rows = opted.as_of("US", "income", "quarter", "AAPL", date(2000, 1, 3))
    assert [(r["period_end"], r["available_at_quality"]) for r in rows] == [(date(1990, 3, 31), "ESTIMATED")]
    assert opted.provenance()["opt_in"] == {"qualities": ["ESTIMATED"], "research_only": False,
                                            "skip_ineligible": False, "reason": "study of 1990s data"}
    skipping = fl.FundamentalsLoader(list(history), opt_in=fl.OptIn(skip_ineligible=True, reason="skip"))
    assert skipping.as_of("US", "income", "quarter", "AAPL", date(2000, 1, 3)) == []
    assert skipping.provenance()["refusals"] == {"ESTIMATED": 1}


def test_opt_ins_need_a_reason_and_known_qualities():
    with pytest.raises(fl.FundamentalsLoadError, match="reason"):
        fl.OptIn(qualities=frozenset({"ESTIMATED"}))
    with pytest.raises(fl.FundamentalsLoadError, match="unknown"):
        fl.OptIn(qualities=frozenset({"GUESSED"}), reason="x")
    fl.OptIn()  # the default needs none


# ── builds ───────────────────────────────────────────────────────────────────
def test_research_only_build_needs_an_explicit_opt_in(tmp_path):
    build = make_build(tmp_path, "in1", "income_statement_in", {"RELIANCE.NS": [
        stmt("RELIANCE.NS", "2026-09-30", "2026-09-30", "Q2", "2027", currency="INR")]},
        retrieved=FIRST_PULL, approval=RESEARCH)
    with pytest.raises(fl.FundamentalsLoadError, match="not backtest-eligible"):
        fl.FundamentalsLoader([build])
    loader = fl.FundamentalsLoader([build], opt_in=fl.OptIn(research_only=True, reason="India research screen"))
    rows = loader.as_of("NSE", "income", "quarter", "RELIANCE", date(2026, 12, 23))
    assert [(r["available_at_quality"], r["instrument_id"]) for r in rows] == [("FIRST_SEEN", RELIANCE)]
    assert rows[0]["available_at"] == pit.session_open("NSE", date(2026, 12, 23))
    unapproved = make_build(tmp_path, "pv", "income_statement", {"AAPL": [
        stmt("AAPL", "2020-06-27", "2020-07-31", "Q3", "2020")]}, retrieved=FIRST_PULL, approval=None)
    with pytest.raises(fl.FundamentalsLoadError, match="not backtest-eligible"):
        fl.FundamentalsLoader([unapproved])


def test_build_is_verified_once_not_per_file(history, monkeypatch):
    calls = []
    original = fl.verify_build
    monkeypatch.setattr(fl, "verify_build", lambda d: calls.append(d) or original(d))
    loader = fl.FundamentalsLoader(list(history), opt_in=fl.OptIn(skip_ineligible=True, reason="x"))
    for day in (date(2020, 8, 3), date(2021, 1, 4), date(2027, 2, 1)):
        loader.as_of("US", "income", "quarter", "AAPL", day)
    assert len(calls) == 2


def test_tampered_or_foreign_builds_are_refused(history, tmp_path):
    first, _ = history
    part = next(first.rglob("part-0.parquet"))
    part.write_bytes(part.read_bytes() + b"x")
    with pytest.raises(fl.FundamentalsLoadError, match="does not match its own record"):
        fl.FundamentalsLoader([first])
    with pytest.raises(fl.FundamentalsLoadError, match="no build"):
        fl.FundamentalsLoader([])
    other = tmp_path / "other" / "build=z"
    other.mkdir(parents=True)
    (other / "_build.json").write_text(json.dumps({"build_id": "z", "table": "reference/fmp_profiles",
                                                   "schema_version": 1, "files": []}))
    with pytest.raises(fl.FundamentalsLoadError, match="not of fundamentals"):
        fl.FundamentalsLoader([other])


def test_preview_builds_are_never_written_into_a_lake(tmp_path):
    with pytest.raises(fl.FundamentalsLoadError, match="inside a lake"):
        fl.write_preview_build(tmp_path / "lake" / "fundamentals", dataset="income_statement", build_id="x",
                               rows_by_file={}, created_utc="2026-12-22T00:00:00+00:00")


def test_datetime_cutoff_and_streaming(history):
    loader = fl.FundamentalsLoader(list(history), opt_in=fl.OptIn(skip_ineligible=True, reason="x"))
    just_before = pit.session_open("US", date(2020, 7, 27)).replace(second=0, minute=29)
    assert q2(loader.as_of("US", "income", "quarter", "AAPL", just_before)) == []
    with pytest.raises(fl.FundamentalsLoadError, match="time zone"):
        loader.as_of("US", "income", "quarter", "AAPL", datetime(2020, 8, 1))
    streamed = list(loader.iter_as_of("US", "income", "quarter", date(2020, 8, 3)))
    assert [r["period_end"] for r in streamed] == [date(2020, 3, 28), date(2020, 6, 27)]
    assert loader.file_keys("US") == [("US", "income", "quarter", "AAPL")]


# ── NSE announcements (E11-S4) ───────────────────────────────────────────────
def nse(symbol, desc, text, an_dt, exch=None):
    return {"symbol": symbol, "desc": desc, "attchmntText": text, "an_dt": an_dt, "exchdisstime": exch or an_dt}


@pytest.mark.parametrize("text,expected", [
    ("Kaynes Technology India Limited has submitted to the Exchange, the financial results for the period ended "
     "September 30, 2026.", date(2026, 9, 30)),
    ("Considered and approved the Unaudited Standalone and Consolidated Financial Results of GB Global Limited, "
     "for the quarter and half year ended 30th September, 2026.", date(2026, 9, 30)),
    ("Approval of Financial Results for the quarter and half yearended 30.09.2026", date(2026, 9, 30)),
    ("Audited Financial Results for the quarter and year ended March 31, 2026", date(2026, 3, 31)),
    ("Financial Results for the quarter ended onSeptember 30, 2026", date(2026, 9, 30)),
    ("Financial Results for the quarter ended 30th Sept 2026", date(2026, 9, 30)),
    ("Financial Results for the quarter ended September 29, 2026", None),  # not a month end
    ("Board Meeting Outcome - Unaudited Financial Results- Q2-2026-27", None),  # no period named
])
def test_period_end_parsing(text, expected):
    assert ad.period_end_in(text) == expected


def test_results_announcements_rules_and_earliest_wins():
    records = [
        nse("RELIANCE", "Outcome of Board Meeting", "Reliance has submitted to the Exchange, the financial results "
            "for the period ended September 30, 2026.", "30-Oct-2026 19:40:11", "30-Oct-2026 19:40:13"),
        nse("RELIANCE", "Integrated Filing- Financial", "Integrated Filing Financial Results for the quarter ended "
            "September 30, 2026", "02-Nov-2026 10:00:00"),
        nse("RELIANCE", "Press Release", "Financial results for the quarter ended September 30, 2026",
            "29-Oct-2026 10:00:00"),  # wrong category: ignored even though earlier
        nse("SETCO", "Outcome of Board Meeting", "Delay in declaration of Financial Results for the quarter ended "
            "September 30, 2026", "13-Nov-2026 16:02:43"),
        nse("INFY", "Board Meeting Intimation", "to consider financial results for the quarter ended "
            "September 30, 2026", "01-Oct-2026 10:00:00"),
        nse("ODD", "Outcome of Board Meeting", "financial results for the quarter ended September 30, 2026",
            "30-Sep-2026 18:00:00"),  # on the period end itself
    ]
    dates = ad.from_records(records, source="test")
    assert dict(dates.by_key) == {("RELIANCE", date(2026, 9, 30)): date(2026, 10, 30)}
    assert dates.lookup("reliance", date(2026, 9, 30)) == date(2026, 10, 30)
    assert dates.stats["announced_on_or_before_period_end"] == 1


def test_raw_batches_are_read_and_hashed(tmp_path):
    batch = tmp_path / "raw" / "nse_announcements" / "ingest=20261222T000000Z" / "announcements.jsonl"
    batch.parent.mkdir(parents=True)
    rec = nse("RELIANCE", "Outcome of Board Meeting", "financial results for the period ended June 30, 2026",
              "18-Jul-2026 15:00:00")
    batch.write_text(json.dumps({"fetched_at": "2026-12-22T00:00:00+00:00", "record": rec}) + "\nnot json\n")
    dates = ad.from_raw_batches(ad.raw_batches(tmp_path))
    assert len(dates) == 1 and dates.source.startswith("nse-ann:")
    assert dates.lookup("RELIANCE", date(2026, 6, 30)) == date(2026, 7, 18)


def test_loader_upgrades_nse_rows_to_announced(tmp_path):
    build = make_build(tmp_path, "in1", "income_statement_in", {"RELIANCE.NS": [
        stmt("RELIANCE.NS", "2026-06-30", "2026-06-30", "Q1", "2027", currency="INR"),  # 175 days: ESTIMATED
        stmt("RELIANCE.NS", "2026-09-30", "2026-09-30", "Q2", "2027", currency="INR"),  # FIRST_SEEN
        stmt("RELIANCE.NS", "2026-03-31", "2026-03-31", "Q4", "2026", currency="INR"),  # announcement after retrieval
    ]}, retrieved=FIRST_PULL, approval=RESEARCH)
    dates = ad.AnnouncementDates({("RELIANCE", date(2026, 6, 30)): date(2026, 7, 18),  # a Saturday
                                  ("RELIANCE", date(2026, 9, 30)): date(2026, 10, 30),
                                  ("RELIANCE", date(2026, 3, 31)): date(2027, 1, 5)}, "nse-ann:test")
    loader = fl.FundamentalsLoader([build], announcements=dates,
                                   opt_in=fl.OptIn(research_only=True, skip_ineligible=True, reason="India"))
    rows = {r["period_end"]: r for r in loader.as_of("NSE", "income", "quarter", "RELIANCE", date(2026, 12, 31))}
    assert rows[date(2026, 6, 30)]["available_at_quality"] == "ANNOUNCED"
    assert rows[date(2026, 6, 30)]["available_at"] == pit.session_open("NSE", date(2026, 7, 20))
    assert rows[date(2026, 9, 30)]["available_at"] == pit.session_open("NSE", date(2026, 11, 2))
    assert date(2026, 3, 31) not in rows  # stays ESTIMATED (skipped): the announcement postdates our pull
    assert loader.provenance()["announcements"] == "nse-ann:test"
    assert loader.upgraded_to_announced == 2


def test_us_rows_are_not_joined_to_nse_announcements(history):
    dates = ad.AnnouncementDates({("AAPL", date(1990, 3, 31)): date(1990, 4, 20)}, "nse-ann:test")
    loader = fl.FundamentalsLoader(list(history), announcements=dates,
                                   opt_in=fl.OptIn(skip_ineligible=True, reason="x"))
    assert loader.as_of("US", "income", "quarter", "AAPL", date(1995, 1, 2)) == []
    assert loader.upgraded_to_announced == 0


# ── re-pull comparison (E15-S2) ──────────────────────────────────────────────
def test_compare_builds_classifies_changes(tmp_path):
    a = make_build(tmp_path, "a", "income_statement", {"AAPL": [
        stmt("AAPL", "2020-03-28", "2020-05-01", "Q2", "2020", net=100),
        stmt("AAPL", "2020-06-27", "2020-07-31", "Q3", "2020"),
        stmt("AAPL", "2020-09-26", "2020-10-30", "Q4", "2020"),
        stmt("AAPL", "2019-12-28", "2020-01-29", "Q1", "2020"),
        stmt("AAPL", "2019-09-28", "2019-10-31", "Q4", "2019"),
    ]}, retrieved=FIRST_PULL)
    b = make_build(tmp_path, "b", "income_statement", {"AAPL": [
        stmt("AAPL", "2020-03-28", "2020-05-01", "Q2", "2020", net=90),  # values
        stmt("AAPL", "2020-06-27", "2020-07-31", "Q3", "2020"),  # unchanged
        stmt("AAPL", "2020-09-26", "2020-10-30", "Q4", "2020", ebitda=7),  # a new field only
        stmt("AAPL", "2019-12-28", "2020-01-30", "Q1", "2020"),  # filing date only
        stmt("AAPL", "2021-03-27", "2021-04-30", "Q2", "2021"),  # new period
    ]}, retrieved=REPULL)
    result = fl.compare_builds(a, b).as_dict()
    assert result["counts"] == {"FIELDS_ONLY": 1, "METADATA_ONLY": 1, "ONLY_A": 1, "ONLY_B": 1,
                                "UNCHANGED": 1, "VALUES_CHANGED": 1}
    assert result["values_changed_share"] == 0.25
    assert result["most_changed_fields"] == {"net_income": 1}
    assert result["by_period_end_year"]["2020"]["VALUES_CHANGED"] == 1
    out = tmp_path / "cmp.json"
    assert cli.main(["builds", str(a), str(b), "--json", str(out)]) == 0
    assert json.loads(out.read_text())["counts"]["VALUES_CHANGED"] == 1
