"""Tests for the corporate-actions, earnings-events, index-membership and fundamentals schemas
(story E08-S2; corporate actions version 2 with ``action_seq`` and earnings events added in E12-S2, ADR-054).

Acceptance (docs/fmp/08-canonical-data-model.md §9): every new table has a written schema
with `schema_version`, and a loader test that fails on an unknown column.

Per table: valid rows pass · unknown column · empty required value · wrong type · value
outside the allowed list · duplicate key · every consistency rule. Then a round trip
through a real build directory, and the loader refusing a different schema version, an
extra column, a missing column and a build modified after it was written.

Offline — fixture rows and a temp directory. No lake file is read or written.

Run:  python -m pytest tests/backtest/test_reference_tables.py -q
"""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, date, datetime, timedelta, timezone
import json
from pathlib import Path
import subprocess
import sys

import pytest

_REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_REPO / "services"))

from backtesting import reference_tables as rt  # noqa: E402
from backtesting.providers.base import ProviderConfigError, ProviderError  # noqa: E402
from backtesting.providers.promote import (  # noqa: E402
    PROVENANCE_COLUMNS,
    Column,
    commit_build,
    write_parquet_files,
)

SEEN = datetime(2026, 12, 21, 10, 30, tzinfo=UTC)
AAPL, MSFT = "US0378331005@US", "US5949181045@US"


def _row(spec: rt.TableSpec, **values) -> dict:
    """A full row: every declared column, provenance filled in, the rest empty unless given."""
    row = dict.fromkeys(spec.column_names())
    row |= {"provider": "fmp", "provider_dataset": f"us_{spec.name}",
            "raw_ref": "quarantine/fmp/us_fixture/ingest=20261221T103000Z#3f2a9c", "retrieved_at": SEEN,
            "schema_version": spec.schema_version}
    return row | values


def _action(**values) -> dict:
    base = {"instrument_id": AAPL, "action_type": "SPLIT", "ex_date": date(2020, 8, 31), "action_seq": 0,
            "ratio_numerator": 4.0,
            "ratio_denominator": 1.0, "price_factor": 0.25, "corroboration": "SINGLE_SOURCE"}
    return _row(rt.CORPORATE_ACTIONS, **(base | values))


def _dividend(**values) -> dict:
    base = {"action_type": "CASH_DIVIDEND", "ex_date": date(2024, 2, 9), "record_date": date(2024, 2, 12),
            "payment_date": date(2024, 2, 15), "announcement_date": date(2024, 2, 1), "ratio_numerator": None,
            "ratio_denominator": None, "price_factor": None, "cash_amount": 0.24, "currency": "USD",
            "corroboration": "CONFIRMED_BY:nse"}
    return _action(**(base | values))


def _earnings(**values) -> dict:
    base = {"instrument_id": AAPL, "symbol": "AAPL", "event_date": date(2026, 10, 30), "eps_actual": 1.85,
            "eps_estimated": 1.77, "revenue_actual": 102_466_000_000.0, "revenue_estimated": 101_700_000_000.0,
            "currency": "USD", "provider_last_updated": date(2026, 12, 14)}
    return _row(rt.EARNINGS_EVENTS, **(base | values))


def _member(**values) -> dict:
    base = {"index_id": "SP500", "instrument_id": AAPL, "member_symbol_raw": "AAPL",
            "effective_from": date(1982, 11, 30)}
    return _row(rt.INDEX_MEMBERSHIP, **(base | values))


def _statement(**values) -> dict:
    base = {"instrument_id": AAPL, "symbol": "AAPL", "fiscal_year": 2024, "fiscal_period": "Q4",
            "period_end": date(2024, 9, 28), "reported_currency": "USD", "filing_date": date(2024, 11, 1),
            "accepted_at": datetime(2024, 11, 1, 6, 1, 36, tzinfo=timezone(timedelta(hours=-4))),
            "available_at": datetime(2024, 11, 4, 13, 30, tzinfo=UTC), "available_at_quality": "FILED",
            "first_seen_at": SEEN, "revision": 0, "values_hash": "9b1c", "revenue": 94_930_000_000.0,
            "net_income": 14_736_000_000, "eps_diluted": 0.97, "extra": json.dumps({"costOfRevenue": 51051000000})}
    return _row(rt.FUNDAMENTALS, **(base | values))


VALID = {
    "corporate_actions": [
        _action(),
        _dividend(),
        _dividend(action_type="SPECIAL_DIVIDEND", cash_amount=0, corroboration="CONFLICT:fmp 0.24 vs nse 0.25"),
        _dividend(action_seq=1, cash_amount=0.10),  # a second, distinct dividend of the same type that day
        _action(action_type="CONSOLIDATION", instrument_id=MSFT, ratio_numerator=1, ratio_denominator=10),
        _action(action_type="DEMERGER", instrument_id=MSFT, ratio_numerator=None, ratio_denominator=None,
                price_factor=None),
        _action(action_type="RIGHTS", instrument_id=MSFT, ratio_numerator=1.0, ratio_denominator=5.0,
                cash_amount=120.0, currency="USD", price_factor=None),
    ],
    "earnings_events": [
        _earnings(),
        _earnings(event_date=date(2027, 1, 29), eps_actual=None, revenue_actual=None),  # scheduled
        _earnings(event_date=date(1985, 12, 31), eps_actual=None, eps_estimated=None, revenue_actual=None,
                  revenue_estimated=None, currency=None, provider_last_updated=None),  # a date and nothing else
        _earnings(instrument_id=MSFT, symbol="MSFT", eps_actual=0.0, currency="USD"),
    ],
    "index_membership": [
        _member(),
        _member(instrument_id=None, member_symbol_raw="OLDCO", effective_from=date(1990, 1, 2),
                effective_to=date(1999, 6, 30), announced_date=date(1999, 6, 20), change_reason="Acquired"),
        _member(instrument_id=None, member_symbol_raw="OLDCO", effective_from=date(2005, 3, 1),
                effective_to=date(2005, 3, 1)),  # left and came back: a second row; one day is a valid spell
    ],
    "fundamentals": [
        _statement(),
        _statement(revision=1, values_hash="77aa", revenue=94_931_000_000.0,
                   first_seen_at=SEEN + timedelta(days=30)),  # a restatement is a new row
        _statement(fiscal_period="Q3", period_end=date(2024, 6, 29), filing_date=None, accepted_at=None,
                   available_at=None, available_at_quality="NONE", extra="{}"),
    ],
}
# (how the first valid row is changed, what the error must say)
BROKEN = {
    "corporate_actions": [
        ({"surprise": 1}, r"columns \['surprise'\] are not in the declared schema"),
        ({"ex_date": None}, "ex_date is required and is empty"),
        ({"instrument_id": None}, "instrument_id is required and is empty"),
        ({"corroboration": None}, "corroboration is required and is empty"),
        ({"raw_ref": None}, "raw_ref is required and is empty"),
        ({"ex_date": "2020-08-31"}, "ex_date='2020-08-31' is not a date"),
        ({"ex_date": datetime(2020, 8, 31, tzinfo=UTC)}, "is not a date"),
        ({"ratio_numerator": "4"}, "ratio_numerator='4' is not a float64"),
        ({"retrieved_at": datetime(2026, 12, 21, 10, 30)}, "is not a timestamp"),  # no time zone
        ({"action_type": "MERGER"}, "action_type='MERGER' is not one of"),
        ({"ratio_denominator": None}, "SPLIT needs ratio_numerator and ratio_denominator"),
        ({"action_type": "BONUS", "ratio_numerator": None}, "BONUS needs ratio_numerator"),
        ({"action_type": "SPLIT_OR_BONUS", "ratio_numerator": None, "ratio_denominator": None},
         "SPLIT_OR_BONUS needs ratio_numerator"),
        ({"action_type": "CONSOLIDATION", "ratio_numerator": None}, "CONSOLIDATION needs ratio_numerator"),
        ({"ratio_denominator": 0.0}, "ratio terms must both be > 0"),
        ({"ratio_numerator": -4.0}, "ratio terms must both be > 0"),
        ({"action_type": "DEMERGER", "ratio_denominator": None}, "given together or not at all"),
        ({"action_type": "CASH_DIVIDEND"}, "CASH_DIVIDEND needs cash_amount"),
        ({"action_type": "SPECIAL_DIVIDEND"}, "SPECIAL_DIVIDEND needs cash_amount"),
        ({"action_type": "CASH_DIVIDEND", "cash_amount": -0.24, "currency": "USD"}, "must be >= 0"),
        ({"action_type": "CASH_DIVIDEND", "cash_amount": 0.24}, "cash_amount needs a currency"),
        ({"cash_amount": 1.0, "currency": " "}, "cash_amount needs a currency"),
        ({"price_factor": 0.0}, "price_factor=0.0 must be > 0"),
        ({"corroboration": "PROBABLY"}, "corroboration='PROBABLY' must be SINGLE_SOURCE"),
        ({"corroboration": "CONFIRMED_BY:"}, "say who or what"),
        ({"corroboration": "CONFLICT: "}, "say who or what"),
        ({"cash_amount": float("nan"), "currency": "USD"}, "cash_amount=nan is not a finite number"),
        ({"price_factor": float("inf")}, "price_factor=inf is not a finite number"),
        ({"instrument_id": "  "}, "instrument_id is required and is blank"),
        ({"schema_version": 1}, "schema_version=1, this table is at 2"),
        ({"action_seq": None}, "action_seq is required and is empty"),
        ({"action_seq": "0"}, "action_seq='0' is not a int64"),
        ({"action_seq": 0.0}, "action_seq=0.0 is not a int64"),
        ({"action_seq": True}, "action_seq=True is not a int64"),
        ({"action_seq": -1}, "action_seq=-1 must be >= 0"),
    ],
    "earnings_events": [
        ({"surprise": 1}, r"columns \['surprise'\] are not in the declared schema"),
        ({"instrument_id": None}, "instrument_id is required and is empty"),
        ({"symbol": None}, "symbol is required and is empty"),
        ({"event_date": None}, "event_date is required and is empty"),
        ({"event_date": "2026-10-30"}, "is not a date"),
        ({"event_date": datetime(2026, 10, 30, tzinfo=UTC)}, "is not a date"),
        ({"eps_actual": "1.85"}, "eps_actual='1.85' is not a float64"),
        ({"provider_last_updated": "2026-12-14"}, "is not a date"),
        ({"currency": None}, "eps_actual needs a currency"),
        ({"currency": " ", "eps_actual": None}, "eps_estimated needs a currency"),
        ({"revenue_actual": float("nan")}, "revenue_actual=nan is not a finite number"),
        ({"symbol": ""}, "symbol is required and is blank"),
        ({"schema_version": 2}, "schema_version=2, this table is at 1"),
    ],
    "index_membership": [
        ({"surprise": 1}, r"columns \['surprise'\] are not in the declared schema"),
        ({"member_symbol_raw": None}, "member_symbol_raw is required and is empty"),
        ({"effective_from": None}, "effective_from is required and is empty"),
        ({"index_id": None}, "index_id is required and is empty"),
        ({"provider": None}, "provider is required and is empty"),
        ({"index_id": 500}, "index_id=500 is not a string"),
        ({"effective_to": "2001-01-01"}, "is not a date"),
        ({"effective_to": date(1982, 11, 29)}, "effective_to 1982-11-29 is before effective_from 1982-11-30"),
        ({"member_symbol_raw": ""}, "member_symbol_raw is required and is blank"),
        ({"schema_version": 7}, "this table is at 1"),
    ],
    "fundamentals": [
        ({"surprise": 1}, r"columns \['surprise'\] are not in the declared schema"),
        ({"first_seen_at": None}, "first_seen_at is required and is empty"),
        ({"values_hash": None}, "values_hash is required and is empty"),
        ({"revision": None}, "revision is required and is empty"),
        ({"extra": None}, "extra is required and is empty"),
        ({"reported_currency": None}, "reported_currency is required and is empty"),
        ({"revision": "0"}, "revision='0' is not a int64"),
        ({"revision": True}, "revision=True is not a int64"),
        ({"fiscal_year": "2024"}, "fiscal_year='2024' is not a int64"),
        ({"revenue": "94930000000"}, "is not a float64"),
        ({"period_end": datetime(2024, 9, 28, tzinfo=UTC)}, "is not a date"),
        ({"accepted_at": datetime(2024, 11, 1, 6, 1)}, "is not a timestamp"),  # no time zone
        ({"available_at": date(2024, 11, 4)}, "is not a timestamp"),
        ({"available_at_quality": "GUESSED"}, "available_at_quality='GUESSED' is not one of"),
        ({"available_at": None}, "available_at is empty but available_at_quality is FILED"),
        ({"available_at": None, "available_at_quality": "ESTIMATED"}, "only NONE has no date"),
        ({"available_at_quality": "NONE"}, "available_at is set but available_at_quality is NONE"),
        ({"revision": -1}, "revision=-1 must be >= 0"),
        ({"extra": "not json"}, "extra is not JSON"),
        ({"extra": '{"a": NaN}'}, "extra is not JSON"),
        ({"extra": "[]"}, "extra must be a JSON object"),
        ({"extra": '"text"'}, "extra must be a JSON object"),
        ({"net_income": float("nan")}, "net_income=nan is not a finite number"),
        ({"values_hash": ""}, "values_hash is required and is blank"),
    ],
}
# per key column, a value that makes a copy of the SECOND valid row a different row
DISTINCT = {
    "corporate_actions": {"instrument_id": MSFT, "action_type": "RIGHTS", "ex_date": date(2024, 5, 10), "action_seq": 3},
    "earnings_events": {"instrument_id": MSFT, "event_date": date(2024, 5, 2)},
    "index_membership": {"index_id": "NDX100", "member_symbol_raw": "OTHERCO", "effective_from": date(1991, 1, 2)},
    "fundamentals": {"instrument_id": MSFT, "symbol": "MSFT", "fiscal_year": 2023, "fiscal_period": "FY",
                     "period_end": date(2024, 9, 30), "revision": 2},
}
TABLES = sorted(rt.ALL_TABLES)
FILES = {"corporate_actions": rt.DATA_FILE, "earnings_events": rt.DATA_FILE, "index_membership": rt.DATA_FILE,
         "fundamentals": "market=US/statement=income/freq=quarter/symbol=AAPL/part-0.parquet"}


# ── the specs ────────────────────────────────────────────────────────────────
def test_the_tables_are_declared_as_doc_08_lists_them():
    assert TABLES == ["corporate_actions", "earnings_events", "fundamentals", "index_membership"]
    assert {s.name: (s.lake, s.table, s.schema_version) for s in rt.ALL_TABLES.values()} == {
        "corporate_actions": ("lake", "reference/corporate_actions", 2),  # ADR-054: action_seq
        "earnings_events": ("lake", "reference/earnings_events", 1),
        "index_membership": ("lake", "reference/index_membership", 1),
        "fundamentals": ("lake", "fundamentals", 1)}
    provenance = ("provider", "provider_dataset", "raw_ref", "retrieved_at", "schema_version")
    assert rt.CORPORATE_ACTIONS.column_names() == (
        "instrument_id", "action_type", "ex_date", "action_seq", "announcement_date", "record_date",
        "payment_date", "ratio_numerator", "ratio_denominator", "cash_amount", "currency", "price_factor",
        "corroboration", *provenance)
    assert rt.CORPORATE_ACTIONS.key == ("instrument_id", "action_type", "ex_date", "action_seq")
    assert rt.EARNINGS_EVENTS.column_names() == (
        "instrument_id", "symbol", "event_date", "eps_actual", "eps_estimated", "revenue_actual",
        "revenue_estimated", "currency", "provider_last_updated", *provenance)
    assert rt.EARNINGS_EVENTS.key == ("instrument_id", "event_date")
    assert {c.name for c in rt.EARNINGS_EVENTS.columns if not c.nullable} == {"instrument_id", "symbol", "event_date"}
    assert rt.INDEX_MEMBERSHIP.column_names() == (
        "index_id", "instrument_id", "member_symbol_raw", "effective_from", "effective_to", "announced_date",
        "change_reason", *provenance)
    assert rt.FUNDAMENTALS.column_names() == (
        "instrument_id", "symbol", "fiscal_year", "fiscal_period", "period_end", "reported_currency",
        "filing_date", "accepted_at", "available_at", "available_at_quality", "first_seen_at", "revision",
        "values_hash", "revenue", "gross_profit", "operating_income", "net_income", "eps_diluted",
        "total_assets", "total_debt", "shareholders_equity", "operating_cash_flow", "capex", "extra",
        *provenance)
    for spec in rt.ALL_TABLES.values():
        assert spec.all_columns()[-len(PROVENANCE_COLUMNS):] == PROVENANCE_COLUMNS
        assert all(not c.nullable for c in spec.all_columns() if c.name in spec.key)
    assert rt.CORPORATE_ACTIONS.enums["action_type"] == (
        "SPLIT", "BONUS", "SPLIT_OR_BONUS", "CONSOLIDATION", "CASH_DIVIDEND", "SPECIAL_DIVIDEND", "DEMERGER", "RIGHTS")
    assert rt.FUNDAMENTALS.enums["available_at_quality"] == ("FILED", "ANNOUNCED", "FIRST_SEEN", "ESTIMATED", "NONE")
    assert dict(rt.INDEX_MEMBERSHIP.enums) == {}  # no column of this table has a fixed list
    by_name = {c.name: c for c in rt.FUNDAMENTALS.columns}
    assert all(by_name[item].type == "float64" and by_name[item].nullable for item in rt.CORE_LINE_ITEMS)
    assert {by_name[n].type for n in ("accepted_at", "available_at", "first_seen_at")} == {"timestamp"}
    assert {c.name for c in rt.INDEX_MEMBERSHIP.columns if c.nullable} == {
        "instrument_id", "effective_to", "announced_date", "change_reason"}


@pytest.mark.parametrize(("change", "message"), [
    ({"columns": (Column("a", "string", nullable=False), Column("a", "string"))}, "column names must be unique"),
    ({"columns": (Column("a", "string", nullable=False), Column("raw_ref", "string"))}, "provenance columns"),
    ({"columns": (Column("a", "text", nullable=False),)}, "type outside"),
    ({"key": ("missing",)}, "key must name distinct required columns"),
    ({"key": ("b",)}, r"not usable: \['b'\]"),  # an empty value cannot be part of a key
    ({"key": ()}, "key must name distinct required columns"),
    ({"enums": {"n": ("X",)}}, "allowed values are given for"),
    ({"enums": {"a": ()}}, "allowed values are given for"),
    ({"schema_version": 0}, "schema_version must be an integer >= 1"),
])
def test_a_badly_declared_table_is_refused_when_it_is_defined(change, message):
    good = {"name": "t", "lake": "lake", "table": "reference/t", "schema_version": 1, "key": ("a",),
            "columns": (Column("a", "string", nullable=False), Column("b", "string"), Column("n", "int64"))}
    assert rt.TableSpec(**good).column_names()[:3] == ("a", "b", "n")
    with pytest.raises(ProviderConfigError, match=message):
        rt.TableSpec(**(good | change))


# ── rows ─────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("name", TABLES)
def test_valid_rows_pass_and_are_left_as_they_were(name):
    rows = [dict(r) for r in VALID[name]]
    assert rt.validate_rows(rt.ALL_TABLES[name], rows, where="fixture") is None
    assert rows == VALID[name]  # nothing stamped, nothing filled in
    assert rt.validate_rows(rt.ALL_TABLES[name], []) is None


@pytest.mark.parametrize(("name", "change", "message"),
                         [(name, change, message) for name in TABLES for change, message in BROKEN[name]])
def test_a_row_outside_the_schema_is_refused(name, change, message):
    spec = rt.ALL_TABLES[name]
    rows = [dict(r) for r in VALID[name]]
    rows.append(rows[0] | change)  # the bad row is the last one, so its number is known
    with pytest.raises(rt.ReferenceTableError, match=message) as caught:
        rt.validate_rows(spec, rows, where="fixture.parquet")
    assert str(caught.value).startswith(f"{spec.table} fixture.parquet row {len(rows) - 1}: ")
    assert isinstance(caught.value, ProviderError)


@pytest.mark.parametrize("name", TABLES)
def test_a_duplicate_key_is_refused(name):
    spec = rt.ALL_TABLES[name]
    rows = [dict(r) for r in VALID[name]]
    twin = dict(rows[1]) | {"raw_ref": "quarantine/fmp/us_fixture/ingest=20270120T000000Z#aa01"}  # only the key matters
    with pytest.raises(rt.ReferenceTableError, match=rf"row {len(rows)}: duplicate key \(.*first seen at row 1"):
        rt.validate_rows(spec, [*rows, twin])
    for column, other in DISTINCT[name].items():  # every key column takes part: change one and the rows differ
        rt.validate_rows(spec, [*rows, twin | {column: other}])
    assert tuple(DISTINCT[name]) == spec.key


def test_an_absent_column_is_read_as_empty():
    row = _member()
    del row["change_reason"], row["instrument_id"]
    rt.validate_rows(rt.INDEX_MEMBERSHIP, [row])
    del row["member_symbol_raw"]
    with pytest.raises(rt.ReferenceTableError, match="row 0: member_symbol_raw is required and is empty"):
        rt.validate_rows(rt.INDEX_MEMBERSHIP, [row])


# ── fundamentals layout ──────────────────────────────────────────────────────
def test_fundamentals_file_gives_the_layout_of_doc_08():
    assert rt.fundamentals_file("US", "income", "quarter", "AAPL") == FILES["fundamentals"]
    assert rt.fundamentals_file("NSE", "cashflow", "annual", "M&M") \
        == "market=NSE/statement=cashflow/freq=annual/symbol=M&M/part-0.parquet"
    assert rt.fundamentals_file("US", "balance", "annual", "BRK.B").endswith("/symbol=BRK.B/part-0.parquet")
    for statement, freq, symbol, message in [
        ("ratios", "annual", "AAPL", "statement 'ratios' is not one of"),
        ("income", "monthly", "AAPL", "freq 'monthly' is not one of"),
        ("income", "annual", "A/B", "symbol 'A/B' cannot be used in a path"),
        ("income", "annual", "../x", "cannot be used in a path"),
        ("income", "annual", ".hidden", "cannot be used in a path"),
        ("income", "annual", "", "cannot be used in a path"),
    ]:
        with pytest.raises(rt.ReferenceTableError, match=message):
            rt.fundamentals_file("US", statement, freq, symbol)
    with pytest.raises(rt.ReferenceTableError, match="market 'U/S' cannot be used in a path"):
        rt.fundamentals_file("U/S", "income", "annual", "AAPL")


# ── builds and the loader ────────────────────────────────────────────────────
def _build(root: Path, spec: rt.TableSpec, rows, *, build_id: str = "b1", columns=None, metadata=None) -> Path:
    """Write one build the way a curator will: checked rows → Parquet → ``_build.json`` → rename."""
    columns = spec.all_columns() if columns is None else columns
    metadata = rt.table_metadata(spec, build_id) if metadata is None else metadata

    def write(tmp: Path) -> list[dict]:
        return write_parquet_files(columns, {FILES[spec.name]: rows}, tmp, metadata=metadata)

    def meta_for(files: list[dict]) -> dict:
        return {"build_id": build_id, "kind": "reference_table", "lake": spec.lake, "table": spec.table,
                "schema_version": spec.schema_version, "rows": sum(f["rows"] for f in files), "files": files}

    return Path(commit_build(root / spec.lake / spec.table, build_id, write, meta_for)["build_dir"])


def test_table_metadata_is_what_the_loader_checks():
    assert rt.table_metadata(rt.FUNDAMENTALS, "abc") == {"schema_version": "1", "table": "fundamentals",
                                                         "build_id": "abc"}


@pytest.mark.parametrize("name", TABLES)
def test_round_trip_through_a_build(name, tmp_path):
    pytest.importorskip("pyarrow")
    spec, rows, file = rt.ALL_TABLES[name], VALID[name], FILES[name]
    rt.validate_rows(spec, rows, where=file)
    build_dir = _build(tmp_path, spec, rows)
    assert build_dir == tmp_path / "lake" / spec.table / "build=b1" and (build_dir / file).is_file()

    table = rt.read_table(spec, build_dir, file=file)
    assert tuple(table.column_names) == spec.column_names() and table.num_rows == len(rows)
    assert {k.decode(): v.decode() for k, v in table.schema.metadata.items()} == rt.table_metadata(spec, "b1")
    assert [f.nullable for f in table.schema] == [c.nullable for c in spec.all_columns()]
    back = table.to_pylist()
    assert back == rows  # every value, empty ones included; timestamps compare as instants
    assert all(v.utcoffset() == timedelta(0) for r in back for v in r.values() if isinstance(v, datetime))
    rt.validate_rows(spec, back, where=file)  # what was read still fits the schema


def test_the_default_file_is_part_0_and_a_file_must_be_named_for_fundamentals(tmp_path):
    pytest.importorskip("pyarrow")
    actions = _build(tmp_path, rt.CORPORATE_ACTIONS, VALID["corporate_actions"])
    assert rt.read_table(rt.CORPORATE_ACTIONS, actions).num_rows == len(VALID["corporate_actions"])
    statements = _build(tmp_path, rt.FUNDAMENTALS, VALID["fundamentals"])
    with pytest.raises(rt.ReferenceTableError, match=r"has no data file 'part-0\.parquet'"):
        rt.read_table(rt.FUNDAMENTALS, statements)
    for file in ("../build=b1/" + FILES["fundamentals"], str(statements / FILES["fundamentals"])):
        with pytest.raises(rt.ReferenceTableError, match="has no data file"):
            rt.read_table(rt.FUNDAMENTALS, statements, file=file)
    with pytest.raises(rt.ReferenceTableError, match=r"no readable _build\.json"):
        rt.read_table(rt.FUNDAMENTALS, tmp_path / "lake" / "fundamentals" / "build=absent", file=FILES["fundamentals"])


@pytest.mark.parametrize("name", TABLES)
def test_the_loader_refuses_another_schema_version(name, tmp_path):
    pytest.importorskip("pyarrow")
    spec, rows, file = rt.ALL_TABLES[name], VALID[name], FILES[name]
    good = _build(tmp_path, spec, rows, build_id="good")
    version = spec.schema_version
    newer_code = replace(spec, schema_version=version + 1)  # code that expects a newer schema refuses an older build
    with pytest.raises(rt.ReferenceTableError, match=f"schema_version '{version}', this code reads {version + 1}"):
        rt.read_table(newer_code, good, file=file)

    newer_file = _build(tmp_path, spec, rows, build_id="v7", metadata=rt.table_metadata(spec, "v7") | {"schema_version": "7"})
    with pytest.raises(rt.ReferenceTableError, match=f"schema_version '7', this code reads {version}"):
        rt.read_table(spec, newer_file, file=file)
    unmarked = _build(tmp_path, spec, rows, build_id="bare", metadata={"table": spec.table})
    with pytest.raises(rt.ReferenceTableError, match=f"schema_version 'missing', this code reads {version}"):
        rt.read_table(spec, unmarked, file=file)
    assert rt.read_table(spec, good, file=file).num_rows == len(rows)


@pytest.mark.parametrize("name", TABLES)
def test_the_loader_refuses_an_unknown_a_missing_or_a_moved_column(name, tmp_path):
    pytest.importorskip("pyarrow")
    spec, rows, file = rt.ALL_TABLES[name], VALID[name], FILES[name]
    declared = spec.all_columns()

    extra = _build(tmp_path, spec, [r | {"surprise": "x"} for r in rows], build_id="extra",
                   columns=(*declared, Column("surprise", "string")))
    with pytest.raises(rt.ReferenceTableError, match=r"unknown \['surprise'\], missing \[\]"):
        rt.read_table(spec, extra, file=file)

    dropped = declared[1].name
    fewer = _build(tmp_path, spec, rows, build_id="fewer", columns=tuple(c for c in declared if c.name != dropped))
    with pytest.raises(rt.ReferenceTableError, match=rf"unknown \[\], missing \['{dropped}'\]"):
        rt.read_table(spec, fewer, file=file)

    renamed = _build(tmp_path, spec, [r | {"surprise": None} for r in rows], build_id="renamed",
                     columns=(Column("surprise", "string"), *declared[1:]))
    with pytest.raises(rt.ReferenceTableError, match=rf"unknown \['surprise'\], missing \['{declared[0].name}'\]"):
        rt.read_table(spec, renamed, file=file)

    moved = _build(tmp_path, spec, rows, build_id="moved", columns=(*declared[1:], declared[0]))
    with pytest.raises(rt.ReferenceTableError, match="same names, different order"):
        rt.read_table(spec, moved, file=file)


@pytest.mark.parametrize("name", TABLES)
def test_the_loader_refuses_a_build_modified_after_it_was_written(name, tmp_path):
    pytest.importorskip("pyarrow")
    spec, rows, file = rt.ALL_TABLES[name], VALID[name], FILES[name]
    build_dir = _build(tmp_path, spec, rows)
    assert rt.read_table(spec, build_dir, file=file).num_rows == len(rows)

    (build_dir / "stray.parquet").write_bytes(b"")  # a file the record does not list
    with pytest.raises(rt.ReferenceTableError, match=r"does not match its own record: unexpected: stray\.parquet"):
        rt.read_table(spec, build_dir, file=file)
    (build_dir / "stray.parquet").unlink()
    assert rt.read_table(spec, build_dir, file=file).num_rows == len(rows)

    original = (build_dir / file).read_bytes()
    (build_dir / file).write_bytes(original[:-8] + bytes(8))  # same size, different content
    with pytest.raises(rt.ReferenceTableError, match=rf"{spec.table}: .* does not match its own record: modified: "):
        rt.read_table(spec, build_dir, file=file)
    (build_dir / file).unlink()
    with pytest.raises(rt.ReferenceTableError, match="does not match its own record: missing: "):
        rt.read_table(spec, build_dir, file=file)


# ── boundaries ───────────────────────────────────────────────────────────────
def test_the_module_needs_only_the_standard_library_to_import_and_validate():
    code = (
        f"import sys; sys.path.insert(0, r'{_REPO / 'services'}');"
        "from datetime import date, datetime, timezone;"
        "from backtesting import reference_tables as rt;"
        "row = dict.fromkeys(rt.INDEX_MEMBERSHIP.column_names()) | {'index_id': 'SP500', 'member_symbol_raw': 'AAPL',"
        " 'effective_from': date(1982, 11, 30), 'provider': 'fmp', 'provider_dataset': 'd', 'raw_ref': 'r#h',"
        " 'retrieved_at': datetime(2026, 12, 21, tzinfo=timezone.utc), 'schema_version': 1};"
        "rt.validate_rows(rt.INDEX_MEMBERSHIP, [row]);"
        "assert rt.fundamentals_file('US', 'income', 'annual', 'AAPL').startswith('market=US/');"
        "bad = sorted(m for m in ('pandas','numpy','pyarrow','qe') if m in sys.modules);"
        "print(bad); sys.exit(1 if bad else 0)"
    )
    out = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stdout + out.stderr
