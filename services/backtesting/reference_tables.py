"""Schemas for the curated reference tables (story E08-S2; earnings events and the corporate-actions
``action_seq`` added in E12-S2).

The column lists are the approved design in ``docs/fmp/08-canonical-data-model.md``
(sections 3, 4 and 5). This module settles what that document left open — types,
nullability, keys, allowed values and row-level consistency — and is the one place
writers and loaders take a table's shape from.

What is here:

    * ``TableSpec`` and the specs ``CORPORATE_ACTIONS``, ``EARNINGS_EVENTS``, ``INDEX_MEMBERSHIP``
      and ``FUNDAMENTALS`` (also by name in ``ALL_TABLES``)
    * ``validate_rows`` — what a writer runs before writing a file
    * ``table_metadata`` — the Parquet schema metadata a writer attaches
    * ``read_table`` — the loader: one file of one build, refused unless it is intact
      and has exactly the declared shape
    * ``fundamentals_file`` — the path of one fundamentals file inside a build

Rules:

    * A spec lists OUR columns. Every table also carries the provenance columns of
      ``backtesting.providers.promote`` (``provider``, ``provider_dataset``, ``raw_ref``,
      ``retrieved_at``, ``schema_version``); ``TableSpec.all_columns`` gives both.
    * ``validate_rows`` checks and nothing else: it stamps no value, fills no default and
      writes no file. An absent column is read as empty. The first problem stops it.
    * Missing means ``None``. A NaN or an infinity in a number column, and a blank string in
      a required column, are refused rather than read as missing.
    * Dates are exchange-local dates; timestamps are timezone-aware and stored as UTC.
    * A schema changes by adding columns only, and every change raises ``schema_version``.
      The loader reads the one version it declares and refuses any other.

Not here (later stories): curators and provider field mappings, how ``available_at`` is
derived (E15-S1), revision detection (E15-S2), and the loaders strategies use.

Standard library only at import. ``read_table`` imports pyarrow when it is called.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
import json
import math
from pathlib import Path, PurePosixPath
from types import MappingProxyType
from typing import Any

from backtesting.pit import available_after_period_end_problem
from backtesting.providers.base import ProviderConfigError, ProviderError
from backtesting.providers.promote import (
    COLUMN_TYPES,
    PROVENANCE_COLUMNS,
    Column,
    check_row,
    verify_build,
)
from backtesting.providers.registry import PromotionRefused

LAKE = "lake"  # the lake root every table here is written under
DATA_FILE = "part-0.parquet"

# A rule looks at one row that already fits the declared types and returns what is wrong, or None.
RowRule = Callable[[Mapping[str, Any]], str | None]


class ReferenceTableError(ProviderError):
    """A row, a file or a build does not fit the table's declared schema. Nothing was written."""


@dataclass(frozen=True)
class TableSpec:
    """The declared shape of one curated table."""

    name: str
    lake: str  # lake root under the data root
    table: str  # table path under the lake root
    schema_version: int
    columns: tuple[Column, ...]  # ours only; the provenance columns are added by all_columns()
    key: tuple[str, ...]  # unique together within one file
    enums: Mapping[str, tuple[str, ...]] = field(default_factory=dict)  # column -> allowed values
    rules: tuple[RowRule, ...] = ()  # row-level consistency, run after types and enums

    def __post_init__(self) -> None:
        reserved = {c.name for c in PROVENANCE_COLUMNS}
        names = [c.name for c in self.columns]
        if not names or len(set(names)) != len(names) or reserved & set(names):
            raise ProviderConfigError(f"table {self.name!r}: column names must be unique, non-empty and "
                                      f"must not include the provenance columns {sorted(reserved)}")
        by_name = {c.name: c for c in self.columns}
        bad = sorted(c.name for c in self.columns if c.type not in COLUMN_TYPES)
        if bad:
            raise ProviderConfigError(f"table {self.name!r}: columns {bad} have a type outside {COLUMN_TYPES}")
        loose = [k for k in self.key if k not in by_name or by_name[k].nullable]
        if not self.key or len(set(self.key)) != len(self.key) or loose:
            raise ProviderConfigError(f"table {self.name!r}: the key must name distinct required columns "
                                      f"(not usable: {loose})")
        odd = sorted(k for k, allowed in self.enums.items()
                     if k not in by_name or by_name[k].type != "string" or not allowed)
        if odd:
            raise ProviderConfigError(f"table {self.name!r}: allowed values are given for {odd}, which are "
                                      "not string columns of the table or have no values")
        if not isinstance(self.schema_version, int) or self.schema_version < 1:
            raise ProviderConfigError(f"table {self.name!r}: schema_version must be an integer >= 1")

    def all_columns(self) -> tuple[Column, ...]:
        return (*self.columns, *PROVENANCE_COLUMNS)

    def column_names(self) -> tuple[str, ...]:
        return tuple(c.name for c in self.all_columns())


# ── corporate actions (doc 08 §3) ─────────────────────────────────────────────
SHARE_COUNT_ACTIONS = ("SPLIT", "BONUS", "SPLIT_OR_BONUS", "CONSOLIDATION")
DIVIDEND_ACTIONS = ("CASH_DIVIDEND", "SPECIAL_DIVIDEND")
ACTION_TYPES = (*SHARE_COUNT_ACTIONS, *DIVIDEND_ACTIONS, "DEMERGER", "RIGHTS")
CORROBORATION_SINGLE = "SINGLE_SOURCE"
CORROBORATION_PREFIXES = ("CONFIRMED_BY:", "CONFLICT:")  # followed by a provider name, or by the detail


def _ratio_rule(row: Mapping[str, Any]) -> str | None:
    numerator, denominator = row.get("ratio_numerator"), row.get("ratio_denominator")
    if row["action_type"] in SHARE_COUNT_ACTIONS and (numerator is None or denominator is None):
        return f"{row['action_type']} needs ratio_numerator and ratio_denominator"
    if (numerator is None) != (denominator is None):
        return "ratio_numerator and ratio_denominator are given together or not at all"
    if numerator is not None and (numerator <= 0 or denominator <= 0):
        return f"ratio terms must both be > 0 (got {numerator!r}:{denominator!r})"
    return None


def _cash_rule(row: Mapping[str, Any]) -> str | None:
    cash = row.get("cash_amount")
    if row["action_type"] in DIVIDEND_ACTIONS and cash is None:
        return f"{row['action_type']} needs cash_amount"
    if cash is not None and cash < 0:
        return f"cash_amount={cash!r} must be >= 0"
    if cash is not None and not (row.get("currency") or "").strip():
        return "cash_amount needs a currency"  # doc 08 §1: a monetary value keeps its currency
    return None


def _price_factor_rule(row: Mapping[str, Any]) -> str | None:
    factor = row.get("price_factor")
    if factor is not None and factor <= 0:
        return f"price_factor={factor!r} must be > 0"
    return None


def _action_seq_rule(row: Mapping[str, Any]) -> str | None:
    return None if row["action_seq"] >= 0 else f"action_seq={row['action_seq']!r} must be >= 0"


def _corroboration_rule(row: Mapping[str, Any]) -> str | None:
    value = row["corroboration"]
    if value == CORROBORATION_SINGLE:
        return None
    if any(value.startswith(p) and value[len(p):].strip() for p in CORROBORATION_PREFIXES):
        return None
    return (f"corroboration={value!r} must be {CORROBORATION_SINGLE}, or start with "
            f"{' or '.join(CORROBORATION_PREFIXES)} and say who or what")


CORPORATE_ACTIONS = TableSpec(
    name="corporate_actions",
    lake=LAKE,
    table="reference/corporate_actions",
    # Version 2 (ADR-054, E12-S2): ``action_seq`` added to the columns and the key. No version-1 build
    # was ever written, so version 2 is the first version on disk.
    schema_version=2,
    columns=(
        # Required: an action that cannot be tied to an instrument is reported by its curator, not stored.
        Column("instrument_id", "string", nullable=False),
        Column("action_type", "string", nullable=False),  # ACTION_TYPES
        Column("ex_date", "date", nullable=False),  # effective date for prices
        # 0 for the first action of one type on one ex-date, 1, 2 … for further DISTINCT ones (ADR-054).
        # Exact duplicates are collapsed by the curator before numbering; the order is the curator's.
        Column("action_seq", "int64", nullable=False),
        Column("announcement_date", "date"),  # these three: empty when the provider does not give them
        Column("record_date", "date"),
        Column("payment_date", "date"),
        # Shares held after : shares held before, so a 2-for-1 split and a 1:1 bonus are both 2:1 and a
        # 1-for-10 consolidation is 1:10. Floats, because providers publish fractional terms (3:2 as 1.5:1).
        Column("ratio_numerator", "float64"),
        Column("ratio_denominator", "float64"),
        Column("cash_amount", "float64"),  # per share, in ``currency``; 0 is allowed
        Column("currency", "string"),  # required beside any cash_amount
        Column("price_factor", "float64"),  # multiplier for earlier prices; empty when it was not derived
        Column("corroboration", "string", nullable=False),  # SINGLE_SOURCE | CONFIRMED_BY:<provider> | CONFLICT:<detail>
    ),
    # Two distinct dividends of one type on one ex-date are real (a regular and an extra payment the
    # provider does not mark as special), so the key carries action_seq (ADR-054).
    key=("instrument_id", "action_type", "ex_date", "action_seq"),
    enums=MappingProxyType({"action_type": ACTION_TYPES}),
    rules=(_ratio_rule, _cash_rule, _price_factor_rule, _action_seq_rule, _corroboration_rule),
)


# ── earnings events (E12-S2) ──────────────────────────────────────────────────
EARNINGS_MONEY_COLUMNS = ("eps_actual", "eps_estimated", "revenue_actual", "revenue_estimated")


def _earnings_currency_rule(row: Mapping[str, Any]) -> str | None:
    given = [name for name in EARNINGS_MONEY_COLUMNS if row.get(name) is not None]
    if given and not (row.get("currency") or "").strip():
        return f"{given[0]} needs a currency"  # doc 08 §1: a monetary value keeps its currency
    return None


EARNINGS_EVENTS = TableSpec(
    name="earnings_events",
    lake=LAKE,
    table="reference/earnings_events",
    schema_version=1,
    columns=(
        Column("instrument_id", "string", nullable=False),  # an unmappable event is reported, not stored
        Column("symbol", "string", nullable=False),  # the provider symbol the row came from
        # The date the provider gives for the results announcement. No time of day: before or after
        # the session is unknown, so a point-in-time reader must treat it as known only after the close.
        Column("event_date", "date", nullable=False),
        # Empty actuals mean "not reported as of retrieved_at" (a scheduled event) or a gap at the provider.
        # Per-share values are as the provider serves them on retrieval; FMP restates them for later
        # splits (AAPL 2019-10-30 is 0.76, reported as 3.03 before the 2020 4:1 split), so they are
        # not as-reported values and must not be read as known on event_date without that adjustment.
        Column("eps_actual", "float64"),
        Column("eps_estimated", "float64"),
        Column("revenue_actual", "float64"),
        Column("revenue_estimated", "float64"),
        Column("currency", "string"),  # required beside any of the four values above
        Column("provider_last_updated", "date"),  # the provider's own last-updated date, when given
    ),
    # One row per instrument and date. The provider gives no fiscal period for these rows, so the
    # date is the only key it supports; a curator that meets two different rows for one date keeps
    # one by a written rule and reports the other.
    key=("instrument_id", "event_date"),
    rules=(_earnings_currency_rule,),
)


# ── index membership (doc 08 §4) ──────────────────────────────────────────────
def _membership_period_rule(row: Mapping[str, Any]) -> str | None:
    start, end = row["effective_from"], row.get("effective_to")
    if end is not None and end < start:
        return f"effective_to {end} is before effective_from {start}"
    return None


INDEX_MEMBERSHIP = TableSpec(
    name="index_membership",
    lake=LAKE,
    table="reference/index_membership",
    schema_version=1,
    columns=(
        Column("index_id", "string", nullable=False),  # our name for the index, e.g. SP500
        Column("instrument_id", "string"),  # empty when a historical member cannot be mapped
        Column("member_symbol_raw", "string", nullable=False),  # the symbol as the source gave it; always kept
        Column("effective_from", "date", nullable=False),  # first date of membership
        Column("effective_to", "date"),  # last date of membership, inclusive; empty = still a member
        Column("announced_date", "date"),  # when the provider gives it
        Column("change_reason", "string"),  # free text from the source
    ),
    # The raw symbol, not instrument_id, because instrument_id may be empty. One row per spell of
    # membership: a symbol that leaves and returns has two rows with different effective_from.
    key=("index_id", "member_symbol_raw", "effective_from"),
    rules=(_membership_period_rule,),
)


# ── fundamentals (doc 08 §5) ──────────────────────────────────────────────────
STATEMENTS = ("income", "balance", "cashflow")
FREQUENCIES = ("annual", "quarter")
AVAILABLE_AT_QUALITIES = ("FILED", "ANNOUNCED", "FIRST_SEEN", "ESTIMATED", "NONE")  # doc 11 §4
NO_AVAILABLE_AT = "NONE"
CORE_LINE_ITEMS = ("revenue", "gross_profit", "operating_income", "net_income", "eps_diluted", "total_assets",
                   "total_debt", "shareholders_equity", "operating_cash_flow", "capex")


def _available_at_rule(row: Mapping[str, Any]) -> str | None:
    quality, available_at = row["available_at_quality"], row.get("available_at")
    if quality == NO_AVAILABLE_AT and available_at is not None:
        return f"available_at is set but available_at_quality is {NO_AVAILABLE_AT}"
    if quality != NO_AVAILABLE_AT and available_at is None:
        return f"available_at is empty but available_at_quality is {quality}; only {NO_AVAILABLE_AT} has no date"
    return None


def _revision_rule(row: Mapping[str, Any]) -> str | None:
    return None if row["revision"] >= 0 else f"revision={row['revision']!r} must be >= 0"


def _not_json(constant: str) -> Any:
    raise ValueError(f"{constant} is not JSON")


def _extra_rule(row: Mapping[str, Any]) -> str | None:
    try:
        parsed = json.loads(row["extra"], parse_constant=_not_json)  # NaN and Infinity are not JSON
    except ValueError as exc:
        return f"extra is not JSON ({exc})"
    return None if isinstance(parsed, dict) else "extra must be a JSON object (use {} when nothing is left over)"


FUNDAMENTALS = TableSpec(
    name="fundamentals",
    lake=LAKE,
    table="fundamentals",
    schema_version=1,
    columns=(
        Column("instrument_id", "string", nullable=False),
        Column("symbol", "string", nullable=False),  # as in the file's symbol= directory
        Column("fiscal_year", "int64", nullable=False),  # as the company labels it
        Column("fiscal_period", "string", nullable=False),  # as the company labels it (FY, Q1 …); no fixed list
        Column("period_end", "date", nullable=False),
        Column("reported_currency", "string", nullable=False),  # every row holds money, so always required
        Column("filing_date", "date"),  # this and accepted_at: as the provider gives them, or empty
        Column("accepted_at", "timestamp"),
        Column("available_at", "timestamp"),  # empty only when the quality is NONE
        Column("available_at_quality", "string", nullable=False),  # AVAILABLE_AT_QUALITIES
        Column("first_seen_at", "timestamp", nullable=False),  # retrieval time of the ingest this build was made from
        Column("revision", "int64", nullable=False),  # 0 in every build: a build is ONE observation; the loader
                                                      # numbers revisions across pinned builds (pit.number_revisions)
        Column("values_hash", "string", nullable=False),  # pit.values_hash: "vh1:" + SHA-256 of the numbers
        # One fixed set for all three statements; an item the statement does not hold is empty.
        *(Column(item, "float64") for item in CORE_LINE_ITEMS),
        Column("extra", "string", nullable=False),  # the remaining provider fields, as a JSON object
    ),
    # Unique within one file. The statement and the frequency are in the file's path, not in the row.
    key=("instrument_id", "symbol", "fiscal_year", "fiscal_period", "period_end", "revision"),
    enums=MappingProxyType({"available_at_quality": AVAILABLE_AT_QUALITIES}),
    rules=(_available_at_rule, _revision_rule, _extra_rule, available_after_period_end_problem),
)

ALL_TABLES: Mapping[str, TableSpec] = MappingProxyType(
    {spec.name: spec for spec in (CORPORATE_ACTIONS, EARNINGS_EVENTS, INDEX_MEMBERSHIP, FUNDAMENTALS)})


def fundamentals_file(market: str, statement: str, freq: str, symbol: str) -> str:
    """The path of one fundamentals file, relative to its build directory."""
    if statement not in STATEMENTS:
        raise ReferenceTableError(f"fundamentals: statement {statement!r} is not one of {list(STATEMENTS)}")
    if freq not in FREQUENCIES:
        raise ReferenceTableError(f"fundamentals: freq {freq!r} is not one of {list(FREQUENCIES)}")
    for label, value in (("market", market), ("symbol", symbol)):
        if not value or "/" in value or value.startswith("."):
            raise ReferenceTableError(f"fundamentals: {label} {value!r} cannot be used in a path "
                                      "(empty, contains '/' or starts with '.')")
    return f"market={market}/statement={statement}/freq={freq}/symbol={symbol}/{DATA_FILE}"


# ── rows ──────────────────────────────────────────────────────────────────────
def _row_problem(spec: TableSpec, columns: Mapping[str, Column], row: Mapping[str, Any]) -> str | None:
    """What is wrong with a row that already fits the declared types, or None."""
    if row["schema_version"] != spec.schema_version:
        return f"schema_version={row['schema_version']!r}, this table is at {spec.schema_version}"
    for name, column in columns.items():
        value = row.get(name)
        if isinstance(value, str) and not column.nullable and not value.strip():
            return f"{name} is required and is blank"
        if isinstance(value, float) and not math.isfinite(value):
            return f"{name}={value!r} is not a finite number (leave a missing value empty)"
    for name, allowed in spec.enums.items():
        value = row.get(name)
        if value is not None and value not in allowed:
            return f"{name}={value!r} is not one of {list(allowed)}"
    for rule in spec.rules:
        problem = rule(row)
        if problem:
            return problem
    return None


def validate_rows(spec: TableSpec, rows: Iterable[Mapping[str, Any]], *, where: str = "") -> None:
    """Refuse rows that do not fit ``spec``. ``rows`` are the rows of ONE file; ``where`` names it.

    Per row: no unknown column, no empty required value, the declared types (provenance
    columns included), allowed values, the table's consistency rules. Across the rows:
    the key is unique. Raises ``ReferenceTableError`` naming the table, the row number
    (from 0) and the problem.
    """
    columns = {c.name: c for c in spec.all_columns()}
    label = f"{spec.table} {where}".strip()
    seen: dict[tuple[Any, ...], int] = {}
    for number, row in enumerate(rows):
        at = f"{label} row {number}"
        try:
            check_row(columns, row, at)
        except PromotionRefused as exc:
            raise ReferenceTableError(str(exc)) from exc
        problem = _row_problem(spec, columns, row)
        if problem:
            raise ReferenceTableError(f"{at}: {problem}")
        key = tuple(row[name] for name in spec.key)
        if key in seen:
            shown = ", ".join(f"{name}={value!s}" for name, value in zip(spec.key, key, strict=True))
            raise ReferenceTableError(f"{at}: duplicate key ({shown}), first seen at row {seen[key]}")
        seen[key] = number


# ── files ─────────────────────────────────────────────────────────────────────
def table_metadata(spec: TableSpec, build_id: str) -> dict[str, str]:
    """The Parquet schema metadata a writer attaches to every file of a build of this table."""
    return {"schema_version": str(spec.schema_version), "table": spec.table, "build_id": build_id}


def read_table(spec: TableSpec, build_dir: Path, *, file: str = DATA_FILE) -> Any:
    """Load one file of one build as a pyarrow Table.

    Fails on a build that no longer matches its own record, a schema version other than the
    spec's, or a column set other than the declared one. ``file`` is relative to the build
    directory (for fundamentals, what ``fundamentals_file`` returns).
    """
    build_dir = Path(build_dir)
    problems = verify_build(build_dir)
    if problems:
        raise ReferenceTableError(f"{spec.table}: {build_dir} does not match its own record: "
                                  f"{'; '.join(problems[:3])}")
    rel = PurePosixPath(file)
    if rel.is_absolute() or ".." in rel.parts or not (build_dir / rel).is_file():
        raise ReferenceTableError(f"{spec.table}: {build_dir} has no data file {file!r}")
    import pyarrow.parquet as pq

    table = pq.read_table(build_dir / rel, partitioning=None)
    where = f"{spec.table}: {build_dir.name}/{file}"
    version = (table.schema.metadata or {}).get(b"schema_version", b"").decode()
    if version != str(spec.schema_version):
        raise ReferenceTableError(f"{where}: schema_version {version or 'missing'!r}, this code reads "
                                  f"{spec.schema_version}")
    names, declared = tuple(table.column_names), spec.column_names()
    if names != declared:
        unknown, missing = sorted(set(names) - set(declared)), sorted(set(declared) - set(names))
        detail = f"unknown {unknown}, missing {missing}" if unknown or missing else "same names, different order"
        raise ReferenceTableError(f"{where}: columns differ from the declared schema ({detail})")
    return table
