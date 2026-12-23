"""Tests for the FMP statement curators (stories E11-S1, E11-S3) and the as-reported check.

What is proven:
    * US statements: one file per (market, statement, freq, symbol); core items per statement, the
      rest in ``extra``; FILED from the filing date, ESTIMATED where the filing date equals the
      period end; accepted_at read in the market zone; revision 0, first_seen_at = retrieval time,
      values_hash set; every row fits ``reference_tables.FUNDAMENTALS``
    * a row whose period label does not match the request, or that lacks a currency, a fiscal year or
      a date, is not stored and is counted; an unresolved symbol is counted by symbol, not stored
    * Indian statements are never FILED (FIRST_SEEN inside the window, ESTIMATED outside); the
      ``.NS`` suffix is dropped from the file's symbol
    * the bulk CSV keeps only ``.NS`` rows, reads numbers from text, and hashes like the JSON endpoint
    * duplicates: exact copies collapse; different copies keep the latest filing and are listed;
      two FMP symbols on one instrument keep the first and report the collision
    * curators(): seven datasets, the fundamentals table per dataset, a version naming the
      instrument build and the session rules; the default NSE calendar loads
    * as-reported: standard core items agree or differ with the XBRL tags, per item and year; a per-share
      value off by a whole-number ratio is counted as split-adjusted, not as a restatement
    * end to end: fetch (scripted) -> validate -> preview curate -> human-gated promote -> loader

Offline. Nothing here contacts FMP, reads a real key, or touches the real lake or quarantine.

Run:  python -m pytest tests/backtest/test_fmp_fundamentals_curators.py -q
"""

from __future__ import annotations

from datetime import UTC, date, datetime
import hashlib
import json
from pathlib import Path
import sys

import pytest

_REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_REPO / "services"))
sys.path.insert(1, str(_REPO))

from backtesting import pit  # noqa: E402
from backtesting import reference_tables as rt  # noqa: E402
from backtesting.fundamentals_loader import FundamentalsLoader, OptIn  # noqa: E402
from backtesting.instrument_resolver import InstrumentResolver  # noqa: E402
from backtesting.providers import fmp  # noqa: E402
from backtesting.providers.fmp import curators_fundamentals as cf  # noqa: E402
from backtesting.providers.registry import RegistryError  # noqa: E402
from backtesting.providers.transport import RawResponse  # noqa: E402
from backtesting.providers.validate import REPORT_JSON, LandedResponse  # noqa: E402

KEY = "FUNDAMENTALS-TEST-KEY-0123456789"
DAY = date(2026, 12, 22)
RETRIEVED = datetime(2026, 12, 22, 16, 5, tzinfo=UTC)
AAPL, IBM, RELIANCE, INFY = "US0378331005@NASDAQ", "US4592001014@NYSE", "INE002A01018@NSE", "INE009A01021@NSE"
RESOLVER = InstrumentResolver.from_rows([
    {"instrument_id": AAPL, "provider_symbols": {"fmp": "AAPL"}},
    {"instrument_id": IBM, "provider_symbols": {"fmp": "IBM"}},
    {"instrument_id": RELIANCE, "provider_symbols": {"fmp": "RELIANCE.NS", "fmp_bse": "RELIANCE.BO"}},
    {"instrument_id": INFY, "provider_symbols": {"fmp": "INFY.NS"}},
], build_id="inst-test")
WD = pit.WeekdaySessions()


def income(symbol: str, period_end: str, filing: str, period: str = "FY", fy: str = "2026", *,
           revenue=1000, net=100, currency: str | None = "USD", accepted: str | None = None) -> dict:
    return {"date": period_end, "symbol": symbol, "reportedCurrency": currency, "cik": "0000320193",
            "filingDate": filing, "acceptedDate": accepted or f"{filing} 16:05:00", "fiscalYear": fy,
            "period": period, "revenue": revenue, "costOfRevenue": revenue - 400, "grossProfit": 400,
            "operatingIncome": 200, "netIncome": net, "eps": 1.5, "epsDiluted": 1.49}


def landed(dataset: str, symbol: str, records: list[dict], *, period: str = "annual",
           retrieved: datetime = RETRIEVED) -> LandedResponse:
    request_hash = hashlib.sha256(f"{dataset}:{symbol}:{period}".encode()).hexdigest()
    return LandedResponse(request_hash, {"symbol": symbol, "period": period}, retrieved,
                          f"quarantine/fmp/dataset={dataset}/ingest_date=2026-12-22#{request_hash}", tuple(records))


def mapped(dataset: str, responses: list[LandedResponse], resolver: InstrumentResolver = RESOLVER):
    return cf.map_dataset(dataset, responses, resolver, sessions=WD)


# ── US ───────────────────────────────────────────────────────────────────────
def test_us_income_rows_map_core_items_extra_and_filed_availability():
    files, report = mapped("income_statement", [landed("income_statement", "AAPL", [
        income("AAPL", "2026-09-26", "2026-11-03", accepted="2026-11-03 08:05:15"),
        income("AAPL", "1985-09-30", "1985-09-30", fy="1985"),
    ])])
    rel = "market=US/statement=income/freq=annual/symbol=AAPL/part-0.parquet"
    assert list(files) == [rel]
    old, new = files[rel]
    assert (new["instrument_id"], new["symbol"], new["fiscal_year"], new["fiscal_period"]) == (AAPL, "AAPL", 2026, "FY")
    assert (new["revenue"], new["gross_profit"], new["operating_income"], new["net_income"], new["eps_diluted"]) == (
        1000.0, 400.0, 200.0, 100.0, 1.49)
    assert new["total_assets"] is None and new["capex"] is None
    assert json.loads(new["extra"]) == {"cik": "0000320193", "costOfRevenue": 600, "eps": 1.5}
    assert new["filing_date"] == date(2026, 11, 3)
    assert new["accepted_at"] == datetime(2026, 11, 3, 13, 5, 15, tzinfo=UTC)  # 08:05 New York (EST)
    assert new["available_at_quality"] == "FILED"
    assert new["available_at"] == pit.session_open("US", date(2026, 11, 4))
    assert (new["revision"], new["first_seen_at"], new["retrieved_at"]) == (0, RETRIEVED, RETRIEVED)
    assert new["values_hash"] == pit.values_hash(new, rt.CORE_LINE_ITEMS)
    assert (new["provider"], new["provider_dataset"], new["schema_version"]) == (
        "fmp", "income_statement", rt.FUNDAMENTALS.schema_version)
    assert old["available_at_quality"] == "ESTIMATED"  # filing date equals period end
    assert report.by_quality == {"FILED": 1, "ESTIMATED": 1} and report.stored == 2 and report.files == 1
    assert report.by_year_quality[2026] == {"FILED": 1} and report.filing_lag_days == [38]
    rt.validate_rows(rt.FUNDAMENTALS, files[rel])


def test_balance_and_cashflow_core_items():
    bal = {"date": "2025-12-31", "symbol": "IBM", "reportedCurrency": "USD", "filingDate": "2026-02-24",
           "acceptedDate": "2026-02-24 16:07:07", "fiscalYear": "2025", "period": "FY", "totalAssets": 5,
           "totalDebt": 2, "totalStockholdersEquity": 3, "cashAndCashEquivalents": 1}
    cash = {"date": "2025-12-31", "symbol": "IBM", "reportedCurrency": "USD", "filingDate": "2026-02-24",
            "acceptedDate": "2026-02-24 16:07:07", "fiscalYear": "2025", "period": "FY", "operatingCashFlow": 7,
            "capitalExpenditure": -4, "netIncome": 9}
    b, _ = mapped("balance_sheet_statement", [landed("balance_sheet_statement", "IBM", [bal])])
    c, _ = mapped("cash_flow_statement", [landed("cash_flow_statement", "IBM", [cash])])
    brow = b["market=US/statement=balance/freq=annual/symbol=IBM/part-0.parquet"][0]
    crow = c["market=US/statement=cashflow/freq=annual/symbol=IBM/part-0.parquet"][0]
    assert (brow["total_assets"], brow["total_debt"], brow["shareholders_equity"], brow["revenue"]) == (5.0, 2.0, 3.0, None)
    assert (crow["operating_cash_flow"], crow["capex"], crow["net_income"]) == (7.0, -4.0, None)
    assert json.loads(crow["extra"]) == {"netIncome": 9}  # the cash-flow statement's net income stays in extra


def test_unusable_rows_and_unresolved_symbols_are_counted_not_stored():
    files, report = mapped("income_statement", [
        landed("income_statement", "AAPL", [
            income("AAPL", "2026-06-27", "2026-08-01", period="Q3"),  # quarter row in an annual response
            income("AAPL", "2025-09-27", "2025-10-31", currency=None),
            income("AAPL", "2024-09-28", "2024-11-01", fy="FY24"),
            {**income("AAPL", "2023-09-30", "2023-11-03"), "date": "not a date"},
            income("AAPL", "2022-09-24", "2022-10-28"),
        ]),
        landed("income_statement", "NOPE", [income("NOPE", "2026-09-30", "2026-11-01")]),
    ])
    assert report.stored == 1 and report.records == 6
    assert report.unusable == {"no integer fiscal year": 1, "no reported currency": 1,
                               "no valid period end (date)": 1,
                               "period label 'Q3' does not match the requested period": 1}
    assert report.unresolved_symbols == {"NOPE": 1}
    assert len(files) == 1


def test_quarter_files_are_separate_from_annual():
    files, report = mapped("income_statement", [
        landed("income_statement", "IBM", [income("IBM", "2026-09-30", "2026-10-22", period="Q3")], period="quarter"),
        landed("income_statement", "IBM", [income("IBM", "2025-12-31", "2026-02-24", fy="2025")], period="annual"),
    ])
    assert sorted(files) == ["market=US/statement=income/freq=annual/symbol=IBM/part-0.parquet",
                             "market=US/statement=income/freq=quarter/symbol=IBM/part-0.parquet"]
    assert report.by_freq == {"annual": 1, "quarter": 1}


# ── India ────────────────────────────────────────────────────────────────────
def test_indian_rows_are_never_filed_and_drop_the_ns_suffix():
    recs = [income("RELIANCE.NS", "2026-09-30", "2026-09-30", period="Q2", fy="2027", currency="INR"),
            income("RELIANCE.NS", "2026-06-30", "2026-08-15", period="Q1", fy="2027", currency="INR"),
            income("RELIANCE.NS", "2013-06-30", "2013-06-30", period="Q1", fy="2014", currency="INR")]
    files, report = mapped("income_statement_in", [landed("income_statement_in", "RELIANCE.NS", recs, period="quarter")])
    rel = "market=NSE/statement=income/freq=quarter/symbol=RELIANCE/part-0.parquet"
    rows = {r["period_end"]: r for r in files[rel]}
    assert rows[date(2026, 9, 30)]["available_at_quality"] == "FIRST_SEEN"  # 83 days after period end
    assert rows[date(2026, 9, 30)]["available_at"] == pit.session_open("NSE", date(2026, 12, 23))
    assert rows[date(2026, 6, 30)]["available_at_quality"] == "ESTIMATED"  # 175 days, even with a later filing date
    assert rows[date(2013, 6, 30)]["available_at_quality"] == "ESTIMATED"
    assert all(r["instrument_id"] == RELIANCE and r["symbol"] == "RELIANCE" for r in files[rel])
    assert "FILED" not in report.by_quality


def test_bulk_keeps_ns_rows_reads_text_numbers_and_hashes_like_json():
    def as_csv_row(record: dict) -> dict:
        return {k: ("" if v is None else str(v)) for k, v in record.items()}

    rec = income("INFY.NS", "2026-09-30", "2026-09-30", period="Q2", fy="2027", currency="INR")
    bulk_resp = LandedResponse("h1", {"year": "2027", "period": "Q2"}, RETRIEVED,
                               "quarantine/fmp/dataset=income_statement_bulk/ingest_date=2026-12-22#h1",
                               (as_csv_row(rec), as_csv_row(income("AAPL", "2026-09-26", "2026-11-03")),
                                as_csv_row(income("INFY.BO", "2026-09-30", "2026-09-30", period="Q2"))))
    bulk, report = mapped("income_statement_bulk", [bulk_resp])
    per_symbol, _ = mapped("income_statement_in", [landed("income_statement_in", "INFY.NS", [rec], period="quarter")])
    rel = "market=NSE/statement=income/freq=quarter/symbol=INFY/part-0.parquet"
    assert list(bulk) == [rel]
    b, j = bulk[rel][0], per_symbol[rel][0]
    assert b["revenue"] == 1000.0 and json.loads(b["extra"])["costOfRevenue"] == 600
    assert b["values_hash"] == j["values_hash"]
    assert report.skipped_by_suffix == {"(none)": 1, "BO": 1}


# ── duplicates ───────────────────────────────────────────────────────────────
def test_exact_duplicates_collapse_and_conflicts_keep_the_latest_filing():
    files, report = mapped("income_statement", [landed("income_statement", "AAPL", [
        income("AAPL", "2026-09-26", "2026-11-03"),
        income("AAPL", "2026-09-26", "2026-11-03"),
        income("AAPL", "2026-09-26", "2026-12-01", net=90),  # an amendment, filed later
    ])])
    rows = files["market=US/statement=income/freq=annual/symbol=AAPL/part-0.parquet"]
    assert len(rows) == 1 and rows[0]["net_income"] == 90.0 and rows[0]["filing_date"] == date(2026, 12, 1)
    assert report.duplicates_collapsed == 1 and report.conflicts_dropped == 1
    assert "kept filing 2026-12-01" in report.conflict_examples[0]


def test_two_symbols_on_one_instrument_keep_the_first():
    resolver = InstrumentResolver.from_rows([{"instrument_id": AAPL, "provider_symbols": {"fmp": "AAPL"}},
                                             {"instrument_id": AAPL, "provider_symbols": {"fmp": "AAPL.OLD"}}],
                                            build_id="dup")
    files, report = mapped("income_statement", [
        landed("income_statement", "AAPL", [income("AAPL", "2026-09-26", "2026-11-03")]),
        landed("income_statement", "AAPL.OLD", [income("AAPL.OLD", "2026-09-26", "2026-11-03")]),
    ], resolver)
    assert list(files) == ["market=US/statement=income/freq=annual/symbol=AAPL/part-0.parquet"]
    assert "AAPL.OLD and AAPL both resolve" in report.instrument_collisions[0]


# ── curators ─────────────────────────────────────────────────────────────────
def test_curators_registration_shape_and_default_sessions():
    built = cf.curators(RESOLVER)
    assert sorted(built) == sorted(cf.ALL_DATASETS) and len(built) == 7
    c = built["income_statement_in"]
    assert (c.lake, c.table, c.schema_version) == ("lake", "fundamentals/dataset=income_statement_in",
                                                    rt.FUNDAMENTALS.schema_version)
    assert c.version.startswith("1+resolver=2+instruments=inst-test+sessions=nse-session-v1:")
    assert built["income_statement"].version == "1+resolver=2+instruments=inst-test+sessions=weekday"
    assert c.columns == rt.FUNDAMENTALS.columns
    c.check()
    out = built["income_statement"].curate([landed("income_statement", "AAPL",
                                                   [income("AAPL", "2026-09-26", "2026-11-03")])])
    assert list(out) == ["market=US/statement=income/freq=annual/symbol=AAPL/part-0.parquet"]
    assert built["income_statement"].curate.last_report.stored == 1


def test_unknown_dataset_is_refused():
    with pytest.raises(rt.ReferenceTableError):
        cf.source_of("profile_bulk")


# ── as-reported ──────────────────────────────────────────────────────────────
def test_compare_as_reported_counts_agreement_per_item_and_year():
    files, _ = mapped("income_statement", [landed("income_statement", "AAPL", [
        income("AAPL", "2026-09-26", "2026-11-03", revenue=478834000000, net=132175000000),
        income("AAPL", "2025-09-27", "2025-10-31", fy="2025", revenue=400, net=100),
        income("AAPL", "2024-09-28", "2024-11-01", fy="2024"),
    ])])
    standard = files["market=US/statement=income/freq=annual/symbol=AAPL/part-0.parquet"]
    reported = LandedResponse("h", {"symbol": "AAPL", "period": "annual"}, RETRIEVED, "x#h", (
        {"symbol": "AAPL", "date": "2026-09-26", "period": "FY", "data": {
            "revenuefromcontractwithcustomerexcludingassessedtax": 478834000000, "netincomeloss": 132175000000,
            "grossprofit": 400, "operatingincomeloss": 200, "earningspersharediluted": 1.49}},
        {"symbol": "AAPL", "date": "2025-09-27", "period": "FY", "data": {"revenues": 450, "netincomeloss": 100,
                                                                          "earningspersharediluted": 5.96}},
        {"symbol": "AAPL", "date": "2009-09-26", "period": "FY", "data": {"revenues": 1}},
    ))
    result = cf.compare_as_reported(standard, [reported])
    assert (result.pairs, result.only_standard, result.only_as_reported) == (2, 1, 1)
    assert result.by_item["revenue"] == {"agree": 1, "differ": 1}
    assert result.by_item["net_income"] == {"agree": 2}
    assert result.by_item["eps_diluted"] == {"agree": 1, "split_ratio": 1}  # 4:1 split since: not a restatement
    assert result.by_year[2025] == {"agree": 1, "differ": 1}
    assert result.differences == [{"symbol": "AAPL", "period_end": "2025-09-27", "item": "revenue",
                                   "standard": 400.0, "as_reported": 450.0}]


# ── through the real gate ────────────────────────────────────────────────────
class FakeStatements:
    auth = "header"

    def __init__(self, bodies: dict[tuple[str, str], list[dict]]):
        self.bodies = bodies

    def get(self, path, params, cap):
        assert path == "income-statement"
        body = json.dumps(self.bodies.get((params["symbol"], params["period"]), [])).encode()
        return RawResponse(200, {}, body, len(body), False, 0.0)


def test_fetch_validate_preview_promote_and_load(tmp_path):
    pq = pytest.importorskip("pyarrow.parquet")
    data, registry = tmp_path / "data", tmp_path / "governance" / "fmp-datasets.toml"
    transport = FakeStatements({
        ("AAPL", "annual"): [income("AAPL", "2026-09-26", "2026-11-03"), income("AAPL", "1990-09-29", "1990-09-29", fy="1990")],
        ("AAPL", "quarter"): [income("AAPL", "2026-09-26", "2026-11-03", period="Q4")],
        ("NOPE", "annual"): [income("NOPE", "2026-09-30", "2026-11-01")],
    })
    curators = cf.curators(RESOLVER, sessions={"US": WD, "NSE": WD})
    adapter = fmp.FmpAdapter(landing_root=data / "quarantine" / "fmp", data_root=data, registry_path=registry,
                             ledger_path=tmp_path / "usage.jsonl", transport=transport, secret_for_redaction=KEY,
                             pace_s=0.0, sleep=lambda _s: None, curators=curators)
    ingest_dir = adapter.ingest_dir("income_statement", DAY)
    plan = adapter.plan("income_statement", {"sets": {"symbol": ["AAPL", "NOPE"], "period": ["annual", "quarter"]}})
    adapter.fetch(plan, ingest_dir)
    report = adapter.validate("income_statement", ingest_dir)
    assert report["verdict"] == "PASS", report["findings"]

    files = adapter.curate("income_statement", ingest_dir, tmp_path / "preview")
    assert sorted(p.relative_to(tmp_path / "preview").as_posix() for p in files) == [
        "market=US/statement=income/freq=annual/symbol=AAPL/part-0.parquet",
        "market=US/statement=income/freq=quarter/symbol=AAPL/part-0.parquet"]
    table = pq.read_table(files[0], partitioning=None)
    assert table.column_names == list(rt.FUNDAMENTALS.column_names())

    with pytest.raises(RegistryError):
        adapter.promote("income_statement", ingest_dir)
    registry.parent.mkdir(parents=True, exist_ok=True)
    registry.write_text("\n".join([
        'schema_version = 1\nprovider = "fmp"\n', "[datasets.income_statement]", 'trust_state = "PROMOTED"',
        "backtest_eligible = true", 'eligibility_note = ""', f'gate_report = "{report["ingest"]}/{REPORT_JSON}"',
        f'gate_report_sha256 = "{report["report_sha256"]}"', 'approved_by = "Test Operator"',
        "approved_on = 2026-12-22"]) + "\n")
    build = adapter.promote("income_statement", ingest_dir)
    build_dir = Path(build["build_dir"])
    assert build_dir.parent == data / "lake" / "fundamentals" / "dataset=income_statement"
    loaded = rt.read_table(rt.FUNDAMENTALS, build_dir,
                           file=rt.fundamentals_file("US", "income", "annual", "AAPL"))
    rt.validate_rows(rt.FUNDAMENTALS, loaded.to_pylist())

    loader = FundamentalsLoader([build_dir], opt_in=OptIn(skip_ineligible=True, reason="test: old rows estimated"))
    assert loader.as_of("US", "income", "annual", "AAPL", date(2026, 11, 3)) == []
    got = loader.as_of("US", "income", "annual", "AAPL", date(2026, 11, 4))
    assert [(r["period_end"], r["available_at_quality"]) for r in got] == [(date(2026, 9, 26), "FILED")]
    assert loader.refusals == {"ESTIMATED": 2}
