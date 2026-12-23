"""Tests for the endpoint catalog and the paging layer (ADR-048, story E09-S2).

The "provider" here is a function over in-memory fixtures that imitates what the
FMP probe observed: a window request returns only the LATEST ``row_cap`` rows,
with HTTP 200 and no hint that anything was dropped.

Acceptance (docs/fmp/14-implementation-roadmap.md §4):
    * 12,000 daily bars are retrieved completely in three windows
    * a 4,000-row calendar response is flagged incomplete

Offline. Nothing here contacts FMP or reads a key.

Run:  python -m pytest tests/backtest/test_provider_catalog_paging.py -q
"""

from __future__ import annotations

from datetime import date, timedelta
import json
from pathlib import Path
import sys

import pytest

_REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_REPO / "services"))

from backtesting.providers.base import FetchRequest, ProviderConfigError  # noqa: E402
from backtesting.providers.catalog import (  # noqa: E402
    CatalogError,
    DatasetSpec,
    load_catalog,
)
from backtesting.providers.fmp import CATALOG_PATH, load_fmp_catalog  # noqa: E402
from backtesting.providers.paging import fetch_paged, inspect_body  # noqa: E402
from backtesting.providers.transport import RawResponse  # noqa: E402

START = date(1990, 1, 1)


def _ok(obj) -> RawResponse:
    body = obj if isinstance(obj, bytes) else json.dumps(obj).encode()
    return RawResponse(200, {}, body, len(body), False, 0.0)


def _daily_provider(days: list[date], cap: int, calls: list[FetchRequest]):
    """Imitates FMP: the latest ``cap`` rows inside [from, to], newest first."""

    def get(request: FetchRequest) -> RawResponse:
        calls.append(request)
        lo, hi = date.fromisoformat(request.params["from"]), date.fromisoformat(request.params["to"])
        rows = sorted((d for d in days if lo <= d <= hi), reverse=True)[:cap]
        return _ok([{"symbol": request.params["symbol"], "date": d.isoformat(), "close": 1.0} for d in rows])

    return get


def _eod_spec(**overrides) -> DatasetSpec:
    base = {
        "name": "eod_full", "path": "historical-price-eod/full", "markets": ("US",), "scope": ("symbol",),
        "paging": "date_window", "row_cap": 5000, "history_start": date(1980, 1, 1),
    }
    return DatasetSpec(**{**base, **overrides})


def _dates_seen(calls, days, cap):
    """Replay the fake provider to collect every date the paged fetch received."""
    seen: list[date] = []
    for request in calls:
        lo, hi = date.fromisoformat(request.params["from"]), date.fromisoformat(request.params["to"])
        seen += sorted((d for d in days if lo <= d <= hi), reverse=True)[:cap]
    return seen


# ── acceptance ───────────────────────────────────────────────────────────────
def test_acceptance_12000_daily_bars_in_three_windows():
    days = [START + timedelta(days=i) for i in range(12_000)]
    calls: list[FetchRequest] = []
    result = fetch_paged(_eod_spec(), {"symbol": "AAPL"}, _daily_provider(days, 5000, calls), today=days[-1])

    assert result.complete and result.reason == "below_row_cap"
    assert [p.rows for p in result.pages] == [5000, 5000, 2000]
    assert result.requests_made == len(calls) == 3 and result.total_rows == 12_000
    seen = _dates_seen(calls, days, 5000)
    assert len(seen) == len(set(seen)) == 12_000 and set(seen) == set(days)  # none missing, none twice
    # each window ends the day before the oldest row of the previous page
    assert calls[1].params["to"] == (date.fromisoformat(calls[0].params["to"]) - timedelta(days=5000)).isoformat()
    assert all(c.params["from"] == "1980-01-01" and c.params["symbol"] == "AAPL" for c in calls)


def test_acceptance_calendar_at_4000_rows_is_flagged_incomplete():
    spec = DatasetSpec(name="dividends_calendar", path="dividends-calendar", markets=("GLOBAL",),
                       scope=("from", "to"), row_cap=4000)
    rows = [{"symbol": f"S{i}", "date": "2026-12-01"} for i in range(4000)]
    result = fetch_paged(spec, {"from": "2026-11-21", "to": "2026-12-21"}, lambda _r: _ok(rows))
    assert not result.complete and result.reason == "at_row_cap_4000_no_further_page"
    assert result.requests_made == 1 and result.total_rows == 4000


# ── cap equality and date-window endings ─────────────────────────────────────
def test_exactly_two_full_pages_needs_a_third_empty_request_to_prove_completeness():
    days = [START + timedelta(days=i) for i in range(10_000)]
    calls: list[FetchRequest] = []
    result = fetch_paged(_eod_spec(), {"symbol": "X"}, _daily_provider(days, 5000, calls), today=days[-1])
    assert result.complete and result.reason == "empty_page"
    assert [p.rows for p in result.pages] == [5000, 5000, 0]


def test_capped_page_reaching_the_window_start_is_complete_without_another_request():
    days = [START + timedelta(days=i) for i in range(5000)]
    calls: list[FetchRequest] = []
    spec = _eod_spec(history_start=START)
    result = fetch_paged(spec, {"symbol": "X"}, _daily_provider(days, 5000, calls), today=days[-1])
    assert result.complete and result.reason == "reached_window_start" and len(calls) == 1


def test_one_row_below_the_cap_is_complete_in_one_request():
    days = [START + timedelta(days=i) for i in range(4999)]
    calls: list[FetchRequest] = []
    result = fetch_paged(_eod_spec(), {"symbol": "X"}, _daily_provider(days, 5000, calls), today=days[-1])
    assert result.complete and result.reason == "below_row_cap" and len(calls) == 1


def test_scope_can_narrow_the_window():
    days = [START + timedelta(days=i) for i in range(12_000)]
    calls: list[FetchRequest] = []
    scope = {"symbol": "X", "from": "2000-01-01", "to": "2000-12-31"}
    result = fetch_paged(_eod_spec(), scope, _daily_provider(days, 5000, calls))
    assert result.complete and result.total_rows == 366
    assert (calls[0].params["from"], calls[0].params["to"]) == ("2000-01-01", "2000-12-31")


def test_capped_page_on_a_single_date_cannot_shrink_and_is_incomplete():
    rows = [{"date": "2026-12-18 10:00:00", "v": i} for i in range(5000)]
    result = fetch_paged(_eod_spec(), {"symbol": "X"}, lambda _r: _ok(rows), today=date(2026, 12, 21))
    assert not result.complete and result.reason == "at_row_cap_within_one_date"
    assert result.requests_made == 1  # it does not loop


def test_capped_page_without_dates_is_incomplete():
    rows = [{"v": i} for i in range(5000)]
    result = fetch_paged(_eod_spec(), {"symbol": "X"}, lambda _r: _ok(rows), today=date(2026, 12, 21))
    assert not result.complete and result.reason == "at_row_cap_without_dates"


def test_rows_newer_than_the_requested_window_are_rejected():
    rows = [{"date": "2027-01-05"}]
    result = fetch_paged(_eod_spec(), {"symbol": "X"}, lambda _r: _ok(rows), today=date(2026, 12, 21))
    assert not result.complete and result.reason == "rows_newer_than_requested_window"


def test_date_window_max_pages_is_a_hard_ceiling():
    days = [START + timedelta(days=i) for i in range(12_000)]
    calls: list[FetchRequest] = []
    result = fetch_paged(_eod_spec(max_pages=2), {"symbol": "X"}, _daily_provider(days, 5000, calls), today=days[-1])
    assert not result.complete and result.reason == "max_pages_2_reached" and len(calls) == 2


def test_window_end_before_start_is_a_configuration_error():
    with pytest.raises(CatalogError):
        fetch_paged(_eod_spec(), {"symbol": "X", "from": "2020-01-01", "to": "2019-01-01"}, lambda _r: _ok([]))


# ── page paging ──────────────────────────────────────────────────────────────
def _paged_provider(total: int, calls: list[FetchRequest], *, page_param="page", size=100):
    def get(request: FetchRequest) -> RawResponse:
        calls.append(request)
        page = int(request.params[page_param])
        limit = int(request.params.get("limit", size))
        return _ok([{"symbol": f"S{i}"} for i in range(page * limit, min(total, (page + 1) * limit))])

    return get


def _list_spec(**overrides) -> DatasetSpec:
    base = {"name": "delisted_companies", "path": "delisted-companies", "markets": ("GLOBAL",),
            "paging": "page", "page_size": 100, "max_pages": 300}
    return DatasetSpec(**{**base, **overrides})


def test_page_paging_stops_on_a_short_page():
    calls: list[FetchRequest] = []
    result = fetch_paged(_list_spec(), {}, _paged_provider(250, calls))
    assert result.complete and result.reason == "short_page"
    assert [p.rows for p in result.pages] == [100, 100, 50]
    assert [(c.params["page"], c.params["limit"]) for c in calls] == [(0, 100), (1, 100), (2, 100)]


def test_page_paging_full_last_page_needs_an_empty_page():
    calls: list[FetchRequest] = []
    result = fetch_paged(_list_spec(), {}, _paged_provider(200, calls))
    assert result.complete and result.reason == "empty_page" and [p.rows for p in result.pages] == [100, 100, 0]


def test_page_paging_without_a_limit_parameter_runs_until_empty():
    spec = _list_spec(name="profile_bulk", path="profile-bulk", page_param="part", limit_param=None, page_size=None)
    calls: list[FetchRequest] = []
    result = fetch_paged(spec, {}, _paged_provider(250, calls, page_param="part"))
    assert result.complete and result.reason == "empty_page"
    assert [c.params for c in calls] == [{"part": 0}, {"part": 1}, {"part": 2}, {"part": 3}]


def test_page_paging_max_pages_is_a_hard_ceiling():
    calls: list[FetchRequest] = []
    result = fetch_paged(_list_spec(max_pages=3), {}, _paged_provider(10_000, calls))
    assert not result.complete and result.reason == "max_pages_3_reached" and len(calls) == 3


# ── failure endings ──────────────────────────────────────────────────────────
@pytest.mark.parametrize(
    ("response", "reason"),
    [
        (RawResponse(500, {}, b"oops", 4, False, 0.0), "http_500"),
        (RawResponse(429, {}, b"{}", 2, False, 0.0), "http_429"),
        (RawResponse(None, {}, b"", 0, False, 0.0, "TimeoutError: timed out"), "transport_error: TimeoutError: timed out"),
        (RawResponse(200, {}, b'[{"date": "2020-01-0', 20, True, 0.0), "truncated_at_byte_cap"),
        (_ok({"Error Message": "Limit Reach"}), "error_body: Limit Reach"),
        (_ok(b"<html>gateway</html>"), "unparseable_body"),
        (_ok(b'"just a string"'), "unexpected_json_shape"),
    ],
)
def test_any_bad_response_ends_the_fetch_as_incomplete(response, reason):
    for spec, scope in ((_eod_spec(), {"symbol": "X"}), (_list_spec(), {}),
                        (DatasetSpec(name="splits", path="splits", markets=("US",), scope=("symbol",)), {"symbol": "X"})):
        result = fetch_paged(spec, scope, lambda _r, response=response: response, today=date(2026, 12, 21))
        assert not result.complete and result.reason == reason and result.requests_made == 1


def test_failure_on_a_later_page_keeps_the_earlier_pages_and_stays_incomplete():
    days = [START + timedelta(days=i) for i in range(12_000)]
    calls: list[FetchRequest] = []
    good = _daily_provider(days, 5000, calls)

    def get(request):
        return good(request) if not calls else RawResponse(503, {}, b"", 0, False, 0.0)

    result = fetch_paged(_eod_spec(), {"symbol": "X"}, get, today=days[-1])
    assert not result.complete and result.reason == "http_503"
    assert [p.rows for p in result.pages] == [5000, None] and result.total_rows == 5000


# ── single-request datasets and body inspection ──────────────────────────────
def test_single_request_dataset_without_a_cap_is_complete_and_empty_is_zero_rows():
    spec = DatasetSpec(name="splits", path="splits", markets=("US",), scope=("symbol",))
    assert fetch_paged(spec, {"symbol": "AAPL"}, lambda _r: _ok([{"date": "2020-08-31"}])).complete
    empty = fetch_paged(spec, {"symbol": "SPY"}, lambda _r: _ok([]))
    assert empty.complete and empty.total_rows == 0  # complete, and visibly empty: never "coverage"


def test_a_json_object_counts_as_one_row():
    spec = DatasetSpec(name="profile", path="profile", markets=("US",), scope=("symbol",))
    assert inspect_body(_ok({"symbol": "AAPL"}), spec)[0] == 1


def test_csv_rows_and_dates_are_counted():
    spec = DatasetSpec(name="eod_bulk", path="eod-bulk", markets=("GLOBAL",), scope=("date",), content_type="csv")
    body = b'"symbol","date","close"\nA.NS,2026-12-18,1\nB,2026-12-21,2\n\n'
    assert inspect_body(_ok(body), spec) == (2, date(2026, 12, 18), date(2026, 12, 21), None)
    assert inspect_body(_ok(b""), spec)[0] == 0
    result = fetch_paged(spec, {"date": "2026-12-21"}, lambda _r: _ok(body))
    assert result.complete and result.total_rows == 2


def test_cap_is_checked_on_csv_too():
    spec = DatasetSpec(name="x", path="x", markets=("GLOBAL",), content_type="csv", row_cap=3)
    assert not fetch_paged(spec, {}, lambda _r: _ok(b"symbol\nA\nB\nC\n")).complete


# ── the catalog ──────────────────────────────────────────────────────────────
def test_the_fmp_catalog_loads_and_declares_the_caps_the_probe_found():
    catalog = load_fmp_catalog()
    assert CATALOG_PATH.name == "catalog.toml" and len(catalog) >= 25
    for name in ("eod_full", "eod_non_split_adjusted", "eod_dividend_adjusted"):
        spec = catalog[name]
        # 1950, not 1980: IBM returned rows back to 1962 when asked (story E05-S1)
        assert (spec.paging, spec.row_cap, spec.history_start) == ("date_window", 5000, date(1950, 1, 1))
    assert catalog["dividends_calendar"].row_cap == 4000
    changes = catalog["symbol_changes"]  # one call with a large limit returns the whole list (story E05-S1)
    assert changes.row_cap == changes.params["limit"] == 20000  # a response that large would be flagged incomplete
    assert (catalog["delisted_companies"].paging, catalog["delisted_companies"].page_size) == ("page", 100)
    assert catalog["profile_bulk"].limit_param is None and catalog["profile_bulk"].page_param == "part"
    for name in ("income_statement", "balance_sheet_statement", "cash_flow_statement"):
        assert catalog[name].row_cap == catalog[name].params["limit"]  # a full page means truncated
    for spec in catalog.values():
        assert spec.evidence, f"{spec.name}: every entry must say what was observed"
        assert spec.path and not spec.path.startswith("/") and "?" not in spec.path
        if spec.paging == "date_window":
            assert spec.row_cap and spec.history_start
    assert "apikey" not in CATALOG_PATH.read_text().replace("No credential belongs", "")


def test_requests_built_from_the_catalog():
    catalog = load_fmp_catalog()
    request = catalog["income_statement"].request({"symbol": "AAPL", "period": "quarter", "ignored": 1})
    assert request.path == "income-statement" and request.dataset == "income_statement"
    assert dict(request.params) == {"limit": 400, "symbol": "AAPL", "period": "quarter"}
    with pytest.raises(CatalogError, match="period"):
        catalog["income_statement"].request({"symbol": "AAPL"})
    with pytest.raises(CatalogError):
        catalog["profile"].request({"symbol": ""})


def _write(tmp_path, body: str) -> Path:
    path = tmp_path / "catalog.toml"
    path.write_text(body)
    return path


_GOOD = 'schema_version = 1\nprovider = "t"\n[datasets.a]\npath = "a"\nmarkets = ["US"]\n'


@pytest.mark.parametrize(
    "body",
    [
        _GOOD.replace("schema_version = 1", "schema_version = 2"),
        _GOOD + "row_capp = 5\n",  # a typo must not silently disable a cap
        _GOOD + 'paging = "cursor"\n',
        _GOOD + 'paging = "date_window"\nhistory_start = 1980-01-01\n',  # no row_cap
        _GOOD + 'paging = "date_window"\nrow_cap = 5000\n',  # no history_start
        _GOOD + 'paging = "date_window"\nrow_cap = 5000\nhistory_start = "1980-01-01"\n',  # quoted date
        _GOOD + 'paging = "date_window"\nrow_cap = 5000\nhistory_start = 1980-01-01\nparams = { from = "2000-01-01" }\n',
        _GOOD + 'paging = "page"\n',  # limit param but no page_size
        _GOOD + 'paging = "page"\npage_size = 100\nparams = { page = 3 }\n',
        _GOOD + 'paging = "page"\npage_size = 100\nscope = ["limit"]\n',
        _GOOD + "page_size = 100\n",  # page_size without page paging
        _GOOD + "row_cap = 0\n",
        _GOOD + "row_cap = true\n",
        _GOOD + 'content_type = "xml"\n',
        _GOOD + 'scope = ["symbol"]\nparams = { symbol = "AAPL" }\n',
        _GOOD.replace('path = "a"', 'path = "/a"'),
        _GOOD.replace('path = "a"', 'path = "a?x=1"'),
        _GOOD.replace('markets = ["US"]', "markets = []"),
        _GOOD.replace("[datasets.a]", "[datasets.Bad-Name]"),
        _GOOD + "\n[extra]\nx = 1\n",
        'schema_version = 1\nprovider = "t"\n',  # no datasets
        "this is not toml [",
    ],
)
def test_invalid_catalogs_are_rejected(tmp_path, body):
    with pytest.raises(CatalogError):
        load_catalog(_write(tmp_path, body))


def test_minimal_catalog_and_missing_file(tmp_path):
    catalog = load_catalog(_write(tmp_path, _GOOD))
    assert catalog["a"].paging == "none" and catalog["a"].row_cap is None
    with pytest.raises(CatalogError):
        load_catalog(tmp_path / "absent.toml")
    assert issubclass(CatalogError, ProviderConfigError)


# ── a declared end-of-list status (Wave 1: profile-bulk ends with HTTP 400) ──
def _parts_getter(parts_with_rows: int, end_status: int, calls: list,
                  body_text: bytes = b"Query Error: Invalid or missing query parameter - part"):
    def get(request):
        part = request.params["part"]
        calls.append(part)
        if part < parts_with_rows:
            body = ("symbol,isin\n" + "".join(f"S{part}_{i},X\n" for i in range(3))).encode()
            return RawResponse(200, {}, body, len(body), False, 0.0)
        return RawResponse(end_status, {}, body_text, len(body_text), False, 0.0)
    return get


def _parts_spec(**change):
    fields = {"name": "bulk", "path": "bulk", "markets": ("GLOBAL",), "paging": "page", "page_param": "part",
              "limit_param": None, "max_pages": 20, "content_type": "csv", "end_of_list_status": 400,
              "end_of_list_text": "Invalid or missing query parameter - part"}
    return DatasetSpec(**(fields | change))


def test_declared_end_of_list_status_ends_a_paged_fetch_as_complete():
    calls: list = []
    result = fetch_paged(_parts_spec(), {}, _parts_getter(4, 400, calls))
    assert (result.complete, result.reason, calls, result.total_rows) == (True, "end_of_list_http_400", [0, 1, 2, 3, 4], 12)


def test_end_of_list_status_is_not_a_general_licence_to_accept_errors():
    # not declared: the same 400 is a failure
    undeclared = fetch_paged(_parts_spec(end_of_list_status=None), {}, _parts_getter(4, 400, []))
    assert (undeclared.complete, undeclared.reason) == (False, "http_400")
    # declared, but the FIRST request is refused: nothing was received, so it is a failure
    first = fetch_paged(_parts_spec(), {}, _parts_getter(0, 400, []))
    assert (first.complete, first.reason) == (False, "http_400")
    # the declared status with a DIFFERENT message (a real error mid-list) is a failure, not the end
    other_text = fetch_paged(_parts_spec(), {}, _parts_getter(2, 400, [], b"Query Error: Invalid date range"))
    assert (other_text.complete, other_text.reason) == (False, "http_400")
    # declared 400, but the provider answered something else
    for status in (404, 429, 500):
        other = fetch_paged(_parts_spec(), {}, _parts_getter(2, status, []))
        assert (other.complete, other.reason) == (False, f"http_{status}")


def test_catalog_validates_end_of_list_status(tmp_path):
    def load(extra: str):
        path = tmp_path / "c.toml"
        path.write_text(f'schema_version = 1\n[datasets.x]\npath = "x"\nmarkets = ["US"]\n{extra}\n')
        return load_catalog(path)["x"]

    ok = 'paging = "page"\nlimit_param = ""\nend_of_list_status = 400\nend_of_list_text = "the end"'
    assert (load(ok).end_of_list_status, load(ok).end_of_list_text) == (400, "the end")
    page = 'paging = "page"\nlimit_param = ""\n'
    for extra in ('end_of_list_status = 400\nend_of_list_text = "x"',  # needs page paging
                  page + "end_of_list_status = 400",  # needs the provider's message too
                  page + 'end_of_list_status = 400\nend_of_list_text = " "',
                  page + 'end_of_list_text = "x"',  # a text without a status
                  *(page + f'end_of_list_status = {s}\nend_of_list_text = "x"' for s in (401, 402, 403, 429, 500)),
                  page + 'end_of_list_status = "400"\nend_of_list_text = "x"'):
        with pytest.raises(CatalogError, match="end_of_list_status"):
            load(extra)
    bulk = load_fmp_catalog()["profile_bulk"]
    assert (bulk.end_of_list_status, bulk.page_param, bulk.limit_param) == (400, "part", None)
    assert bulk.end_of_list_text == "Invalid or missing query parameter - part"
    assert [n for n, spec in load_fmp_catalog().items() if spec.end_of_list_status] == ["profile_bulk"]  # nowhere else
