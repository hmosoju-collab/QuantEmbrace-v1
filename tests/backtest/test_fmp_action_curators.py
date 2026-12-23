"""Tests for the FMP corporate-action and earnings curators (stories E12-S2 and E12-S3).

What is proven:
    * splits: SPLIT / CONSOLIDATION (US) and SPLIT_OR_BONUS / CONSOLIDATION (India), ratio as
      shares after : before, price_factor = denominator / numerator, unusable terms not stored
    * dividends: cash_amount is FMP's ``dividend`` (not ``adjDividend``), dates kept only when valid,
      SPECIAL_DIVIDEND only for FMP's exact ``Special`` label, currency from the market
    * earnings: values as given, currency only beside a value, scheduled rows kept, one row per date
      with a written tie-break
    * a symbol that does not resolve is not stored and is counted by symbol
    * ADR-054: exact duplicates collapse and are counted; distinct same-type rows on one ex-date get
      action_seq 0, 1, … in the declared order, whatever order they arrived in
    * every file is validated against ``reference_tables``; the curators carry the table path,
      schema version and an instrument-build-bound version
    * end to end: fetch (scripted) → validate → preview and human-gated promote with these curators

Offline — a scripted transport and temp directories. Nothing here contacts FMP, reads a real key,
or touches the real lake, quarantine area or registry.

Run:  python -m pytest tests/backtest/test_fmp_action_curators.py -q
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
import hashlib
import json
from pathlib import Path
import sys

import pytest

_REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_REPO / "services"))

from backtesting import reference_tables as rt  # noqa: E402
from backtesting.instrument_resolver import InstrumentResolver  # noqa: E402
from backtesting.providers import fmp  # noqa: E402
from backtesting.providers.fmp import curators_actions as ca  # noqa: E402
from backtesting.providers.registry import PromotionRefused, RegistryError  # noqa: E402
from backtesting.providers.transport import RawResponse  # noqa: E402
from backtesting.providers.validate import REPORT_JSON, LandedResponse  # noqa: E402

KEY = "ACTIONS-TEST-KEY-0123456789"
DAY = date(2026, 12, 22)
RETRIEVED = datetime(2026, 12, 22, 16, 5, tzinfo=UTC)
AAPL, NVDA, TSLA, GE = "US0378331005@NASDAQ", "US67066G1040@NASDAQ", "US88160R1014@NASDAQ", "US3696043013@NYSE"
RELIANCE, INFY = "INE002A01018@NSE", "INE009A01021@NSE"
RESOLVER = InstrumentResolver.from_rows([
    {"instrument_id": AAPL, "provider_symbols": {"fmp": "AAPL"}, "valid_from": "1980-12-12"},
    {"instrument_id": NVDA, "provider_symbols": json.dumps({"fmp": "NVDA"})},
    {"instrument_id": TSLA, "provider_symbols": {"fmp": "TSLA"}},
    {"instrument_id": GE, "provider_symbols": {"fmp": "GE"}},
    {"instrument_id": RELIANCE, "provider_symbols": {"fmp": "RELIANCE.NS", "fmp_bse": "RELIANCE.BO", "nse": "RELIANCE"}},
    {"instrument_id": INFY, "provider_symbols": {"fmp": "INFY.NS", "nse": "INFY"}},
], build_id="inst-test")


def _landed(dataset: str, symbol: str, records: list[dict]) -> LandedResponse:
    request_hash = hashlib.sha256(f"{dataset}:{symbol}".encode()).hexdigest()
    return LandedResponse(request_hash, {"symbol": symbol}, RETRIEVED,
                          f"quarantine/fmp/dataset={dataset}/ingest_date=2026-12-22#{request_hash}", tuple(records))


def _split(symbol: str, when: str, num, den, split_type: str = "stock-split") -> dict:
    return {"symbol": symbol, "date": when, "numerator": num, "denominator": den, "splitType": split_type}


def _div(symbol: str, when: str, dividend, adj=None, record: str = "", payment: str = "", declared: str = "",
         frequency: str = "Quarterly") -> dict:
    return {"symbol": symbol, "date": when, "recordDate": record, "paymentDate": payment,
            "declarationDate": declared, "adjDividend": dividend if adj is None else adj, "dividend": dividend,
            "yield": 0.4, "frequency": frequency}


def _earn(symbol: str, when: str, eps=None, eps_est=None, rev=None, rev_est=None, updated: str | None = "2026-12-14") -> dict:
    return {"symbol": symbol, "date": when, "epsActual": eps, "epsEstimated": eps_est, "revenueActual": rev,
            "revenueEstimated": rev_est, "lastUpdated": updated}


def _map(dataset: str, by_symbol: dict[str, list[dict]]):
    return ca.map_dataset(dataset, [_landed(dataset, s, r) for s, r in by_symbol.items()], RESOLVER)


# ── splits ───────────────────────────────────────────────────────────────────
def test_us_splits_map_to_split_and_consolidation_with_ratio_after_to_before():
    files, report = _map("splits", {
        "AAPL": [_split("AAPL", "2020-08-31", 4, 1), _split("AAPL", "2014-06-09", 7, 1)],
        "NVDA": [_split("NVDA", "2024-06-10", 10, 1)],
        "GE": [_split("GE", "2021-08-02", 1, 8)],
    })
    assert list(files) == ["market=US/part-0.parquet"]
    rows = files["market=US/part-0.parquet"]
    assert [tuple(r[k] for k in ("instrument_id", "action_type", "ex_date", "action_seq")) for r in rows] == [
        (AAPL, "SPLIT", date(2014, 6, 9), 0), (AAPL, "SPLIT", date(2020, 8, 31), 0),
        (GE, "CONSOLIDATION", date(2021, 8, 2), 0), (NVDA, "SPLIT", date(2024, 6, 10), 0)]
    aapl = rows[1]
    assert (aapl["ratio_numerator"], aapl["ratio_denominator"], aapl["price_factor"]) == (4.0, 1.0, 0.25)
    assert (rows[2]["ratio_numerator"], rows[2]["ratio_denominator"], rows[2]["price_factor"]) == (1.0, 8.0, 8.0)
    assert (aapl["cash_amount"], aapl["currency"], aapl["record_date"], aapl["corroboration"]) == (
        None, None, None, "SINGLE_SOURCE")
    assert tuple(aapl) == rt.CORPORATE_ACTIONS.column_names()
    assert (aapl["provider"], aapl["provider_dataset"], aapl["schema_version"]) == ("fmp", "splits", 2)
    assert aapl["raw_ref"] == _landed("splits", "AAPL", []).raw_ref and aapl["retrieved_at"] == RETRIEVED
    assert report.stored == 4 and report.by_type == {"SPLIT": 3, "CONSOLIDATION": 1}
    rt.validate_rows(rt.CORPORATE_ACTIONS, rows)


def test_indian_splits_are_split_or_bonus_and_go_to_the_nse_partition():
    files, report = _map("splits_in", {
        "RELIANCE.NS": [_split("RELIANCE.NS", "2024-10-28", 2, 1), _split("RELIANCE.NS", "2017-09-07", 2, 1)],
        "INFY.NS": [_split("INFY.NS", "2018-09-04", 2, 1), _split("INFY.NS", "2001-01-01", 3, 2)],
        "RELIANCE.BO": [_split("RELIANCE.BO", "2009-11-26", 1, 5)],  # a .BO symbol resolves through fmp_bse
    })
    assert list(files) == ["market=BSE/part-0.parquet", "market=NSE/part-0.parquet"]
    nse = files["market=NSE/part-0.parquet"]
    assert {r["action_type"] for r in nse} == {"SPLIT_OR_BONUS"}
    three_two = next(r for r in nse if r["ex_date"] == date(2001, 1, 1))
    assert three_two["price_factor"] == pytest.approx(2 / 3)
    bse = files["market=BSE/part-0.parquet"][0]
    assert (bse["instrument_id"], bse["action_type"], bse["price_factor"]) == (RELIANCE, "CONSOLIDATION", 5.0)
    assert report.by_market == {"BSE": 1, "NSE": 4}


@pytest.mark.parametrize(("num", "den", "reason"), [
    (None, 1, "ratio term missing"), (2, "", "ratio term missing"), (0, 1, "ratio term <= 0"),
    (2, -1, "ratio term <= 0"), (3, 3, "ratio 1:1"), ("x", 1, "ratio term missing"), (float("nan"), 1, "ratio term missing"),
])
def test_a_split_with_unusable_terms_is_not_stored_and_is_counted(num, den, reason):
    files, report = _map("splits", {"AAPL": [_split("AAPL", "2020-08-31", 4, 1), _split("AAPL", "2021-01-04", num, den)]})
    assert len(files["market=US/part-0.parquet"]) == 1
    assert [k for k in report.unusable if k.startswith(reason)] and sum(report.unusable.values()) == 1
    assert report.unusable_examples[0].startswith(reason)


@pytest.mark.parametrize(("dataset", "split_type", "num", "den", "expected"), [
    # (action_type, ratio_numerator, ratio_denominator, price_factor) or the reason it is not stored
    ("splits", "stock-dividend", 51, 50, ("BONUS", 51.0, 50.0, 50 / 51)),
    ("splits_in", "stock-dividend", 2, 1, ("SPLIT_OR_BONUS", 2.0, 1.0, 0.5)),
    ("splits_in", "bonus-issue", 5, 2, ("SPLIT_OR_BONUS", 5.0, 2.0, 0.4)),  # PASHUPATI 2026-11-13
    ("splits", "bonus-issue", 2, 1, ("BONUS", 2.0, 1.0, 0.5)),
    ("splits_in", "bonus-issue", 1, 2, "bonus-issue with fewer shares after than before"),
    ("splits", "stock-dividend", 807, 1000, "stock-dividend with fewer shares after than before"),
    ("splits_in", "stock-split", 1, 10, ("CONSOLIDATION", 1.0, 10.0, 10.0)),
    ("splits", "spin-off", 1281, 1000, ("DEMERGER", None, None, 1000 / 1281)),  # GE 2023-01-04 (GEHC)
    ("splits", "rights-issue", 1059, 1000, ("RIGHTS", None, None, 1000 / 1059)),
    ("splits", None, 4521, 5000, "splitType None not mapped"),
    ("splits", "reverse-merger", 2, 1, "splitType 'reverse-merger' not mapped"),
])
def test_split_type_decides_what_a_row_is(dataset, split_type, num, den, expected):
    symbol = "INFY.NS" if dataset == "splits_in" else "GE"
    files, report = _map(dataset, {symbol: [_split(symbol, "2023-01-04", num, den, split_type)]})
    if isinstance(expected, str):
        assert files == {} and report.unusable == {expected: 1}
        return
    (row,) = next(iter(files.values()))
    assert (row["action_type"], row["ratio_numerator"], row["ratio_denominator"]) == expected[:3]
    assert row["price_factor"] == pytest.approx(expected[3]) and row["cash_amount"] is None


def test_string_terms_and_dates_are_read_and_a_bad_date_is_not_guessed():
    files, report = _map("splits", {"AAPL": [_split("AAPL", "2020-08-31", "4", "1"), _split("AAPL", "2020-13-01", 2, 1),
                                             _split("AAPL", "31/08/2020", 2, 1), _split("AAPL", None, 2, 1)]})
    assert [r["ratio_numerator"] for r in files["market=US/part-0.parquet"]] == [4.0]
    assert report.unusable == {"no valid date": 3}


def test_an_unresolved_symbol_is_not_stored_and_is_counted_by_symbol():
    files, report = _map("splits", {"AAPL": [_split("AAPL", "2020-08-31", 4, 1)],
                                    "ZZZZ": [_split("ZZZZ", "2020-01-02", 2, 1), _split("ZZZZ", "2010-01-04", 2, 1)],
                                    "QQQQ": [_split("QQQQ", "2020-01-02", 1, 2)]})
    assert len(files["market=US/part-0.parquet"]) == 1
    assert report.unresolved_rows == 3 and report.unresolved_symbols == {"ZZZZ": 2, "QQQQ": 1}
    assert report.as_dict()["unresolved_symbol_list"] == ["QQQQ", "ZZZZ"]
    _, nothing = _map("splits", {"ZZZZ": [_split("ZZZZ", "2020-01-02", 2, 1)]})
    assert nothing.stored == 0 and nothing.unresolved_rows == 1


def test_the_symbol_is_taken_from_the_request_when_a_record_has_none():
    files, _ = _map("splits", {"AAPL": [{"date": "2020-08-31", "numerator": 4, "denominator": 1, "splitType": "stock-split"}]})
    assert files["market=US/part-0.parquet"][0]["instrument_id"] == AAPL


# ── dividends ────────────────────────────────────────────────────────────────
def test_dividends_keep_the_unadjusted_amount_and_valid_dates_only():
    files, report = _map("dividends_in", {"RELIANCE.NS": [
        _div("RELIANCE.NS", "2024-08-19", 10, adj=5, record="2024-08-19", payment="2024-08-29", declared="2024-08-19",
             frequency="Annual"),
        _div("RELIANCE.NS", "2026-06-05", 6, record="2026-06-05", payment="2026-07-19", declared=""),
    ]})
    rows = files["market=NSE/part-0.parquet"]
    old, new = rows
    assert (old["action_type"], old["cash_amount"], old["currency"]) == ("CASH_DIVIDEND", 10.0, "INR")
    assert (old["record_date"], old["payment_date"], old["announcement_date"]) == (
        date(2024, 8, 19), date(2024, 8, 29), date(2024, 8, 19))
    assert new["announcement_date"] is None  # "" is not a date
    assert all(r["ratio_numerator"] is None and r["price_factor"] is None for r in rows)
    assert report.by_type == {"CASH_DIVIDEND": 2}


@pytest.mark.parametrize(("frequency", "kind"), [
    ("Special", "SPECIAL_DIVIDEND"), ("special", "CASH_DIVIDEND"), ("Irregular", "CASH_DIVIDEND"),
    ("Annual", "CASH_DIVIDEND"), ("", "CASH_DIVIDEND"), (None, "CASH_DIVIDEND"),
])
def test_a_dividend_is_special_only_when_fmp_labels_it_exactly_so(frequency, kind):
    files, _ = _map("dividends", {"AAPL": [_div("AAPL", "2024-02-09", 0.24, frequency=frequency)]})
    row = files["market=US/part-0.parquet"][0]
    assert (row["action_type"], row["currency"], row["cash_amount"]) == (kind, "USD", 0.24)


def test_a_regular_and_a_special_dividend_on_one_day_are_different_keys():
    files, report = _map("dividends", {"AAPL": [_div("AAPL", "2004-11-15", 0.08), _div("AAPL", "2004-11-15", 3.0, frequency="Special")]})
    rows = files["market=US/part-0.parquet"]
    assert [(r["action_type"], r["action_seq"], r["cash_amount"]) for r in rows] == [
        ("CASH_DIVIDEND", 0, 0.08), ("SPECIAL_DIVIDEND", 0, 3.0)]
    assert report.same_day_multiples == 0 and report.by_type == {"CASH_DIVIDEND": 1, "SPECIAL_DIVIDEND": 1}


def test_a_dividend_without_an_amount_is_not_stored_and_zero_is_kept():
    files, report = _map("dividends", {"AAPL": [_div("AAPL", "2024-02-09", None), _div("AAPL", "2024-05-10", 0),
                                                _div("AAPL", "2024-08-12", -1.0)]})
    assert [r["cash_amount"] for r in files["market=US/part-0.parquet"]] == [0.0]
    assert report.unusable == {"no dividend amount": 1, "negative dividend amount": 1}


# ── ADR-054: duplicates and action_seq ───────────────────────────────────────
def test_exact_duplicates_collapse_and_distinct_same_day_dividends_are_numbered():
    regular = _div("AAPL", "2012-12-07", 2.65, record="2012-12-11", payment="2012-12-27")
    extra = _div("AAPL", "2012-12-07", 1.00, record="2012-12-11", payment="2012-12-27")
    files, report = _map("dividends", {"AAPL": [regular, extra, dict(regular)]})
    rows = files["market=US/part-0.parquet"]
    assert [(r["action_seq"], r["cash_amount"]) for r in rows] == [(0, 1.0), (1, 2.65)]  # cash ascending
    assert report.duplicates_collapsed == 1 and report.same_day_multiples == 1
    assert report.same_day_examples == [f"{AAPL} CASH_DIVIDEND 2012-12-07 seq 1: cash 2.65"]
    rt.validate_rows(rt.CORPORATE_ACTIONS, rows)


def test_action_seq_does_not_depend_on_arrival_order_and_ties_go_to_the_dates_then_raw_ref():
    a = _div("AAPL", "2012-12-07", 1.0, record="2012-12-11", payment="2012-12-28")
    b = _div("AAPL", "2012-12-07", 1.0, record="2012-12-11", payment="2012-12-27")
    c = _div("AAPL", "2012-12-07", 1.0, record="", payment="2012-12-27")  # empty record date sorts first
    first, _ = _map("dividends", {"AAPL": [a, b, c]})
    second, _ = _map("dividends", {"AAPL": [c, a, b]})
    assert first == second
    order = [(r["record_date"], r["payment_date"]) for r in first["market=US/part-0.parquet"]]
    assert order == [(None, date(2012, 12, 27)), (date(2012, 12, 11), date(2012, 12, 27)),
                     (date(2012, 12, 11), date(2012, 12, 28))]
    # the same row in two responses (two symbols resolving to one instrument): collapses, smallest raw_ref kept
    twin_resolver = InstrumentResolver.from_rows([{"instrument_id": AAPL, "provider_symbols": {"fmp": "AAPL"}},
                                                  {"instrument_id": AAPL, "provider_symbols": {"fmp": "AAPL.X"}}],
                                                 build_id="t")
    resps = [_landed("dividends", s, [_div("AAPL", "2020-02-07", 0.77)]) for s in ("AAPL", "AAPL.X")]
    files, report = ca.map_dataset("dividends", resps, twin_resolver)
    assert len(files["market=US/part-0.parquet"]) == 1 and report.duplicates_collapsed == 1
    assert files["market=US/part-0.parquet"][0]["raw_ref"] == min(r.raw_ref for r in resps)


def test_a_split_and_a_consolidation_on_one_day_are_different_keys_and_two_splits_are_numbered():
    files, report = _map("splits", {"TSLA": [_split("TSLA", "2022-08-25", 3, 1), _split("TSLA", "2022-08-25", 1, 2),
                                             _split("TSLA", "2022-08-25", 5, 1)]})
    rows = files["market=US/part-0.parquet"]
    assert [(r["action_type"], r["action_seq"], r["ratio_numerator"]) for r in rows] == [
        ("CONSOLIDATION", 0, 1.0), ("SPLIT", 0, 3.0), ("SPLIT", 1, 5.0)]
    assert report.same_day_multiples == 1


# ── earnings ─────────────────────────────────────────────────────────────────
def test_earnings_rows_keep_values_and_scheduled_events():
    files, report = _map("earnings", {"AAPL": [
        _earn("AAPL", "2027-01-29", eps_est=2.67, rev_est=138_000_000_000, updated="2026-12-16"),
        _earn("AAPL", "2026-10-30", eps=1.85, eps_est=1.77, rev=102_466_000_000, rev_est=101_700_000_000),
        _earn("AAPL", "1985-12-31", updated=None),  # nothing but a date: kept, no currency
    ]})
    rows = files["market=US/part-0.parquet"]
    assert tuple(rows[0]) == rt.EARNINGS_EVENTS.column_names()
    old, reported, scheduled = rows
    assert (old["eps_actual"], old["currency"], old["provider_last_updated"]) == (None, None, None)
    assert (reported["symbol"], reported["event_date"], reported["eps_actual"], reported["revenue_actual"],
            reported["currency"], reported["provider_last_updated"]) == (
        "AAPL", date(2026, 10, 30), 1.85, 102_466_000_000.0, "USD", date(2026, 12, 14))
    assert (scheduled["eps_actual"], scheduled["eps_estimated"]) == (None, 2.67)
    assert report.by_type == {"REPORTED": 1, "SCHEDULED_OR_NO_ACTUAL": 2}
    assert (reported["provider_dataset"], reported["schema_version"]) == ("earnings", 1)


def test_two_different_earnings_rows_on_one_date_keep_the_latest_update_and_count_the_other():
    stale = _earn("AAPL", "2024-08-01", eps=1.40, updated="2024-08-01")
    fresh = _earn("AAPL", "2024-08-01", eps=1.40, eps_est=1.35, updated="2024-11-01")
    files, report = _map("earnings", {"AAPL": [stale, fresh, dict(fresh)]})
    rows = files["market=US/part-0.parquet"]
    assert len(rows) == 1 and rows[0]["provider_last_updated"] == date(2024, 11, 1)
    assert report.duplicates_collapsed == 1 and report.same_date_conflicts == 1
    assert "dropped AAPL eps 1.4 (updated 2024-08-01)" in report.conflict_examples[0]
    # equal update dates: the row with more values wins; then the smallest raw_ref
    sparse, full = _earn("AAPL", "2024-08-01", eps=1.40), _earn("AAPL", "2024-08-01", eps=1.40, rev=85e9)
    files, _ = _map("earnings", {"AAPL": [sparse, full]})
    assert files["market=US/part-0.parquet"][0]["revenue_actual"] == 85e9


# ── the curators ─────────────────────────────────────────────────────────────
def test_curators_declare_their_tables_versions_and_validate_their_rows():
    built = ca.curators(RESOLVER)
    assert sorted(built) == ["dividends", "dividends_in", "earnings", "splits", "splits_in"]
    for dataset, curator in built.items():
        curator.check()
        spec = rt.EARNINGS_EVENTS if dataset == "earnings" else rt.CORPORATE_ACTIONS
        assert (curator.dataset, curator.lake, curator.table, curator.schema_version, curator.version) == (
            dataset, "lake", f"{spec.table}/dataset={dataset}", spec.schema_version, "1+resolver=2+instruments=inst-test")
        assert curator.columns == spec.columns
    assert built["splits"].table == "reference/corporate_actions/dataset=splits"
    catalog = fmp.load_fmp_catalog()
    assert all(d in catalog for d in built)
    assert set(catalog["splits_in"].markets) == {"IN"} and set(catalog["earnings"].markets) == {"US"}
    out = built["splits"].curate([_landed("splits", "AAPL", [_split("AAPL", "2020-08-31", 4, 1)])])
    assert list(out) == ["market=US/part-0.parquet"]


def test_a_row_the_table_refuses_stops_the_whole_file(monkeypatch):
    original = ca.split_row

    def broken(record, resp, dataset):
        row, symbol, problem = original(record, resp, dataset)
        return row | {"corroboration": "MAYBE"}, symbol, problem

    monkeypatch.setattr(ca, "split_row", broken)
    with pytest.raises(rt.ReferenceTableError, match=r"dataset=splits market=US/part-0\.parquet row 0: corroboration='MAYBE'"):
        _map("splits", {"AAPL": [_split("AAPL", "2020-08-31", 4, 1)]})
    with pytest.raises(ValueError, match="no action curator"):
        ca.map_dataset("profile_bulk", [], RESOLVER)


def test_market_and_resolver_key_follow_the_suffix():
    assert ca.market_of("RELIANCE.NS") == ("NSE", "INR") and ca.market_of("reliance.bo") == ("BSE", "INR")
    assert ca.market_of("BRK-B") == ("US", "USD")
    assert (ca.resolver_key("X.BO"), ca.resolver_key("X.NS"), ca.resolver_key("X")) == ("fmp_bse", "fmp", "fmp")


# ── through the real gate ────────────────────────────────────────────────────
class FakePerSymbol:
    """A scripted per-symbol FMP endpoint returning JSON lists."""

    auth = "header"

    def __init__(self, path: str, bodies: dict[str, list[dict]]):
        self.path, self.bodies = path, bodies

    def get(self, path, params, cap):
        assert path == self.path
        body = json.dumps(self.bodies.get(params["symbol"], [])).encode()
        return RawResponse(200, {}, body, len(body), False, 0.0)


def test_fetch_validate_preview_and_promote_with_the_action_curators(tmp_path):
    pq = pytest.importorskip("pyarrow.parquet")
    data, registry = tmp_path / "data", tmp_path / "governance" / "fmp-datasets.toml"
    transport = FakePerSymbol("splits", {"AAPL": [_split("AAPL", "2020-08-31", 4, 1), _split("AAPL", "2014-06-09", 7, 1)],
                                         "GE": [_split("GE", "2021-08-02", 1, 8)],
                                         "NOPE": [_split("NOPE", "2020-01-02", 2, 1)]})
    adapter = fmp.FmpAdapter(landing_root=data / "quarantine" / "fmp", data_root=data, registry_path=registry,
                             ledger_path=tmp_path / "usage.jsonl", transport=transport, secret_for_redaction=KEY,
                             pace_s=0.0, sleep=lambda _s: None, curators=ca.curators(RESOLVER))
    ingest_dir = adapter.ingest_dir("splits", DAY)
    adapter.fetch(adapter.plan("splits", {"items": [{"symbol": s} for s in ("AAPL", "GE", "NOPE", "TSLA")]}), ingest_dir)
    report = adapter.validate("splits", ingest_dir)
    assert report["verdict"] == "PASS", report["findings"]

    preview_dir = tmp_path / "preview"
    files = adapter.curate("splits", ingest_dir, preview_dir)
    assert files == [preview_dir / "market=US/part-0.parquet"]
    table = pq.read_table(files[0], partitioning=None)
    assert table.column_names == list(rt.CORPORATE_ACTIONS.column_names())
    assert (table.schema.metadata[b"schema_version"], table.schema.metadata[b"table"]) == (
        b"2", b"reference/corporate_actions/dataset=splits")
    assert [(r["instrument_id"], r["ex_date"], r["action_seq"]) for r in table.to_pylist()] == [
        (AAPL, date(2014, 6, 9), 0), (AAPL, date(2020, 8, 31), 0), (GE, date(2021, 8, 2), 0)]  # NOPE not stored

    with pytest.raises(RegistryError):  # no registry entry: refused
        adapter.promote("splits", ingest_dir)
    assert not (data / "lake").exists()
    registry.parent.mkdir(parents=True, exist_ok=True)
    registry.write_text("\n".join([
        'schema_version = 1\nprovider = "fmp"\n', "[datasets.splits]", 'trust_state = "PROMOTED"',
        "backtest_eligible = true", 'eligibility_note = ""', f'gate_report = "{report["ingest"]}/{REPORT_JSON}"',
        f'gate_report_sha256 = "{report["report_sha256"]}"', 'approved_by = "Test Operator"',
        "approved_on = 2026-12-22"]) + "\n")
    build = adapter.promote("splits", ingest_dir)
    build_dir = Path(build["build_dir"])
    assert build_dir.parent == data / "lake" / "reference" / "corporate_actions" / "dataset=splits"
    loaded = rt.read_table(rt.CORPORATE_ACTIONS, build_dir, file="market=US/part-0.parquet")
    assert loaded.num_rows == 3
    rt.validate_rows(rt.CORPORATE_ACTIONS, loaded.to_pylist())

    other = fmp.FmpAdapter(landing_root=data / "quarantine" / "fmp", data_root=data, registry_path=registry,
                           ledger_path=tmp_path / "usage.jsonl", transport=transport, secret_for_redaction=KEY,
                           curators=ca.curators(InstrumentResolver.from_rows([], build_id="empty")))
    with pytest.raises(PromotionRefused, match="produced no rows"):  # nothing resolves: nothing to promote
        other.curate("splits", ingest_dir, tmp_path / "preview2")
    assert timedelta(0) == loaded.to_pylist()[0]["retrieved_at"].utcoffset()


def test_the_module_needs_only_the_standard_library_to_import_and_map():
    import subprocess

    code = (
        f"import sys; sys.path.insert(0, r'{_REPO / 'services'}');"
        "from datetime import datetime, timezone;"
        "from backtesting.instrument_resolver import InstrumentResolver;"
        "from backtesting.providers.fmp import curators_actions as ca;"
        "from backtesting.providers.validate import LandedResponse;"
        "r = InstrumentResolver.from_rows([{'instrument_id': 'X@US', 'provider_symbols': {'fmp': 'X'}}], build_id='b');"
        "resp = LandedResponse('h', {'symbol': 'X'}, datetime(2026, 12, 22, tzinfo=timezone.utc), 'q#h',"
        " ({'symbol': 'X', 'date': '2020-01-02', 'numerator': 2, 'denominator': 1, 'splitType': 'stock-split'},));"
        "files, report = ca.map_dataset('splits', [resp], r); assert report.stored == 1;"
        "bad = sorted(m for m in ('pandas', 'numpy', 'pyarrow', 'qe') if m in sys.modules);"
        "print(bad); sys.exit(1 if bad else 0)"
    )
    out = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stdout + out.stderr
