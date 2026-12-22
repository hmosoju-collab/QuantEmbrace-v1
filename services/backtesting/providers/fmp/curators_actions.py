"""FMP curators for corporate actions and earnings dates (stories E12-S2 and E12-S3).

Datasets and where their rows go (``reference_tables`` gives each table's shape):

    splits        (US)  -> lake/reference/corporate_actions/dataset=splits/…/market=US/part-0.parquet
    dividends     (US)  -> lake/reference/corporate_actions/dataset=dividends/…/market=US/part-0.parquet
    splits_in     (NSE) -> lake/reference/corporate_actions/dataset=splits_in/…/market=NSE/part-0.parquet
    dividends_in  (NSE) -> lake/reference/corporate_actions/dataset=dividends_in/…/market=NSE/part-0.parquet
    earnings      (US)  -> lake/reference/earnings_events/dataset=earnings/…/market=US/part-0.parquet

``curators(resolver)`` returns the five curators, mapped through one instrument-master build
(the build id is part of each curator's version). A curator is a mapping only: it grants no
approval, and ``promote`` still refuses a dataset the registry has not approved.

Rules of the mapping (FMP field names appear only in this module):

    * ``instrument_id`` comes from ``InstrumentResolver.resolve(symbol, on=<date>)`` (key ``fmp``;
      ``fmp_bse`` for a ``.BO`` symbol). A row whose symbol does not resolve is not stored; it is
      counted in the report by symbol.
    * Ex-date is FMP's ``date``. Record, payment and declaration dates are kept when FMP gives a
      valid ISO date and are null otherwise ("" is common for ``declarationDate``).
    * Splits: FMP's ``splits`` list carries a ``splitType``, and only some types change the share
      count. Per type (any other value, or none, is not stored and is counted):
        - ``stock-split``: ratio = shares after : shares before = FMP ``numerator : denominator``.
          US: numerator > denominator is SPLIT, numerator < denominator is CONSOLIDATION. India: FMP
          reports bonus issues as splits, so numerator > denominator is SPLIT_OR_BONUS (the
          ledger's own kind) and numerator < denominator is CONSOLIDATION.
        - ``stock-dividend`` or ``bonus-issue`` with numerator > denominator: a share-count increase
          FMP labels as a stock dividend or bonus: BONUS (US) or SPLIT_OR_BONUS (India, as doc 08
          decides for every Indian bonus), ratio as above. With numerator < denominator the label
          contradicts the terms (in the 2026-12-22 US data these are spin-offs and merger
          reclassifications, e.g. AIV 2020-12-01, JCI 2016-09-06): not stored, counted.
        - ``spin-off``: DEMERGER. FMP's terms here are a price-adjustment factor, not a share
          ratio (GE 2023-01-04 is 1281:1000), so the ratio is left empty and only
          ``price_factor`` = denominator / numerator is kept.
        - ``rights-issue``: RIGHTS, likewise with ``price_factor`` only and no cash amount.
      ``price_factor`` = denominator / numerator for every stored row (multiplier for earlier
      prices). A row with a missing, zero, negative or equal (1:1) term is not stored and is counted.
    * Dividends: ``cash_amount`` = FMP ``dividend`` (the amount as declared, per share at the time;
      ``adjDividend`` is restated for later splits and spin-offs and is not stored: AAPL 2020-08-07
      is 0.82 declared, 0.205 adjusted). SPECIAL_DIVIDEND only when FMP's ``frequency`` is exactly
      ``Special`` (FMP's own label, kept as a single-source claim; it is not always right, e.g. some
      2003 T quarterly rows carry it). Every other value, ``Irregular`` included, is CASH_DIVIDEND;
      nothing is inferred from the amount or the yield. ``currency`` is
      the market's (USD for US symbols, INR for NSE/BSE); FMP gives no currency per dividend, so an
      ADR or a foreign issuer that declares in another currency is not detected here. ``price_factor``
      is not derived for dividends (it needs the prior close). A row without ``dividend`` is not stored.
    * Corroboration is SINGLE_SOURCE. The comparison with the detector ledger is a report
      (``scripts/backtest/reconcile_corporate_actions.py``), never a change to these rows.
    * Duplicates (ADR-054): rows whose mapped fields are all equal collapse to one (the copy with the
      smallest ``raw_ref`` is kept) and are counted. Distinct rows of one type on one ex-date for one
      instrument get ``action_seq`` 0, 1, … in the order (cash_amount, ratio_numerator,
      ratio_denominator, record_date, payment_date, announcement_date, raw_ref), empty values first.
      The ratio terms are empty for dividends, so for them the order is exactly ADR-054's.
    * Earnings: one row per (instrument, date). ``eps_actual``/``eps_estimated``/``revenue_actual``/
      ``revenue_estimated`` and ``lastUpdated`` as FMP gives them; ``currency`` is the market's (same
      caveat as dividends: FMP does not state the currency of these values). FMP's EPS values are
      restated for later splits (AAPL 2019-10-30: 0.76, reported as 3.03; NVDA 2024-05-22: 0.61,
      reported as 6.12), so they are stored as served, not as reported. FMP gives no fiscal
      period and no time of day for these rows. Exact duplicates collapse; two DIFFERENT rows for one
      instrument and date keep the one with the latest ``lastUpdated``, then the one with more values,
      then the smallest ``raw_ref``; the others are counted and listed in the report.

Every file is checked with ``reference_tables.validate_rows`` before it is returned, so a row
that does not fit the table refuses the build.

Standard library only at import.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
import math
import re
from typing import Any

from backtesting.instrument_resolver import InstrumentResolver, curator_version
from backtesting.providers.promote import Curator
from backtesting.providers.validate import LandedResponse
from backtesting.reference_tables import (
    CORPORATE_ACTIONS,
    CORROBORATION_SINGLE,
    DATA_FILE,
    EARNINGS_EVENTS,
    TableSpec,
    validate_rows,
)

PROVIDER = "fmp"
CURATOR_BASE_VERSION = "1"

SPLITS, DIVIDENDS, SPLITS_IN, DIVIDENDS_IN, EARNINGS = "splits", "dividends", "splits_in", "dividends_in", "earnings"
SPLIT_DATASETS = (SPLITS, SPLITS_IN)
DIVIDEND_DATASETS = (DIVIDENDS, DIVIDENDS_IN)
INDIAN_DATASETS = (SPLITS_IN, DIVIDENDS_IN)
ALL_DATASETS = (SPLITS, DIVIDENDS, SPLITS_IN, DIVIDENDS_IN, EARNINGS)

# market partition and currency by symbol suffix
_MARKETS = {".NS": ("NSE", "INR"), ".BO": ("BSE", "INR")}
_US = ("US", "USD")

# FMP field names — the only place they are written
_F_SYMBOL, _F_DATE = "symbol", "date"
_F_NUM, _F_DEN, _F_SPLIT_TYPE = "numerator", "denominator", "splitType"
_STOCK_SPLIT, _SPIN_OFF, _RIGHTS = "stock-split", "spin-off", "rights-issue"
_BONUS_TYPES = ("stock-dividend", "bonus-issue")
_F_DIVIDEND, _F_RECORD, _F_PAYMENT, _F_DECLARED = "dividend", "recordDate", "paymentDate", "declarationDate"
_F_FREQUENCY, _SPECIAL = "frequency", "Special"
_F_EARNINGS = {"epsActual": "eps_actual", "epsEstimated": "eps_estimated",
               "revenueActual": "revenue_actual", "revenueEstimated": "revenue_estimated"}
_F_LAST_UPDATED = "lastUpdated"

_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_ORDER_FIELDS = ("cash_amount", "ratio_numerator", "ratio_denominator", "record_date", "payment_date",
                 "announcement_date", "raw_ref")
_PROVENANCE_FREE = ("raw_ref", "retrieved_at")  # not part of "all mapped fields equal"
EXAMPLES = 20  # how many examples of each counted problem the report keeps


# ── small parsers ────────────────────────────────────────────────────────────
def _iso_date(value: Any) -> date | None:
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    if not isinstance(value, str) or not _ISO_DATE_RE.match(value.strip()):
        return None
    try:
        return date.fromisoformat(value.strip())
    except ValueError:
        return None


def _number(value: Any) -> float | None:
    """A finite number as float, else None (FMP sends null, "" or occasionally text)."""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        out = float(value)
    elif isinstance(value, str) and value.strip():
        try:
            out = float(value)
        except ValueError:
            return None
    else:
        return None
    return out if math.isfinite(out) else None


def market_of(symbol: str) -> tuple[str, str]:
    """(market partition, currency) of an FMP symbol, from its suffix."""
    upper = symbol.upper()
    for suffix, found in _MARKETS.items():
        if upper.endswith(suffix):
            return found
    return _US


def resolver_key(symbol: str) -> str:
    return "fmp_bse" if symbol.upper().endswith(".BO") else "fmp"


def _symbol(record: Mapping[str, Any], resp: LandedResponse) -> str | None:
    value = record.get(_F_SYMBOL)
    if not isinstance(value, str) or not value.strip():
        value = resp.params.get("symbol")
    return value.strip() if isinstance(value, str) and value.strip() else None


# ── the report ───────────────────────────────────────────────────────────────
@dataclass
class CurateReport:
    """What one curate run kept, dropped and why. Counts are rows unless named otherwise."""

    dataset: str
    responses: int = 0
    records: int = 0
    stored: int = 0
    unresolved_rows: int = 0
    unresolved_symbols: Counter = field(default_factory=Counter)  # symbol -> rows
    unusable: Counter = field(default_factory=Counter)  # reason -> rows
    unusable_examples: list[str] = field(default_factory=list)
    duplicates_collapsed: int = 0
    duplicate_examples: list[str] = field(default_factory=list)
    same_day_multiples: int = 0  # rows stored with action_seq > 0
    same_day_examples: list[str] = field(default_factory=list)
    same_date_conflicts: int = 0  # earnings rows dropped for a different row on the same date
    conflict_examples: list[str] = field(default_factory=list)
    by_type: Counter = field(default_factory=Counter)
    by_market: Counter = field(default_factory=Counter)

    def drop(self, reason: str, example: str) -> None:
        self.unusable[reason] += 1
        if len(self.unusable_examples) < EXAMPLES:
            self.unusable_examples.append(f"{reason}: {example}")

    def as_dict(self) -> dict[str, Any]:
        return {
            "dataset": self.dataset, "responses": self.responses, "records": self.records, "stored": self.stored,
            "unresolved_rows": self.unresolved_rows, "unresolved_symbols": len(self.unresolved_symbols),
            "unresolved_symbol_list": sorted(self.unresolved_symbols),
            "unusable": dict(sorted(self.unusable.items())), "unusable_examples": self.unusable_examples,
            "duplicates_collapsed": self.duplicates_collapsed, "duplicate_examples": self.duplicate_examples,
            "same_day_multiples": self.same_day_multiples, "same_day_examples": self.same_day_examples,
            "same_date_conflicts": self.same_date_conflicts, "conflict_examples": self.conflict_examples,
            "by_type": dict(sorted(self.by_type.items())), "by_market": dict(sorted(self.by_market.items())),
        }


# ── one record -> one row (or a reason it is not stored) ─────────────────────
def _base(record: Mapping[str, Any], resp: LandedResponse, dataset: str, spec: TableSpec
          ) -> tuple[dict[str, Any] | None, str | None, str | None]:
    """Common part of a row. Returns (row, symbol, problem)."""
    symbol = _symbol(record, resp)
    if symbol is None:
        return None, None, "no symbol"
    when = _iso_date(record.get(_F_DATE))
    if when is None:
        return None, symbol, "no valid date"
    row = {"provider": PROVIDER, "provider_dataset": dataset, "schema_version": spec.schema_version,
           "raw_ref": resp.raw_ref, "retrieved_at": resp.retrieved_at}
    return row | {"_date": when}, symbol, None


def split_row(record: Mapping[str, Any], resp: LandedResponse, dataset: str) -> tuple[dict[str, Any] | None, str, str | None]:
    """(row without instrument_id/action_seq, symbol, problem)."""
    row, symbol, problem = _base(record, resp, dataset, CORPORATE_ACTIONS)
    if row is None:
        return None, symbol or "?", problem
    num, den = _number(record.get(_F_NUM)), _number(record.get(_F_DEN))
    if num is None or den is None:
        return None, symbol, "ratio term missing"
    if num <= 0 or den <= 0:
        return None, symbol, "ratio term <= 0"
    if num == den:
        return None, symbol, "ratio 1:1 (no change in share count)"
    split_type = record.get(_F_SPLIT_TYPE)
    india = dataset in INDIAN_DATASETS
    ratio: tuple[float | None, float | None] = (num, den)
    if split_type == _STOCK_SPLIT:
        kind = ("SPLIT_OR_BONUS" if india else "SPLIT") if num > den else "CONSOLIDATION"
    elif split_type in _BONUS_TYPES:
        if num < den:
            return None, symbol, f"{split_type} with fewer shares after than before"
        kind = "SPLIT_OR_BONUS" if india else "BONUS"
    elif split_type == _SPIN_OFF:
        kind, ratio = "DEMERGER", (None, None)
    elif split_type == _RIGHTS:
        kind, ratio = "RIGHTS", (None, None)
    else:
        return None, symbol, f"splitType {split_type!r} not mapped"
    ex_date = row.pop("_date")
    return row | {
        "action_type": kind, "ex_date": ex_date, "announcement_date": None, "record_date": None,
        "payment_date": None, "ratio_numerator": ratio[0], "ratio_denominator": ratio[1], "cash_amount": None,
        "currency": None, "price_factor": den / num, "corroboration": CORROBORATION_SINGLE,
    }, symbol, None


def dividend_row(record: Mapping[str, Any], resp: LandedResponse, dataset: str) -> tuple[dict[str, Any] | None, str, str | None]:
    row, symbol, problem = _base(record, resp, dataset, CORPORATE_ACTIONS)
    if row is None:
        return None, symbol or "?", problem
    cash = _number(record.get(_F_DIVIDEND))
    if cash is None:
        return None, symbol, "no dividend amount"
    if cash < 0:
        return None, symbol, "negative dividend amount"
    ex_date = row.pop("_date")
    return row | {
        "action_type": "SPECIAL_DIVIDEND" if record.get(_F_FREQUENCY) == _SPECIAL else "CASH_DIVIDEND",
        "ex_date": ex_date,
        "announcement_date": _iso_date(record.get(_F_DECLARED)), "record_date": _iso_date(record.get(_F_RECORD)),
        "payment_date": _iso_date(record.get(_F_PAYMENT)), "ratio_numerator": None, "ratio_denominator": None,
        "cash_amount": cash, "currency": market_of(symbol)[1], "price_factor": None,
        "corroboration": CORROBORATION_SINGLE,
    }, symbol, None


def earnings_row(record: Mapping[str, Any], resp: LandedResponse, dataset: str) -> tuple[dict[str, Any] | None, str, str | None]:
    row, symbol, problem = _base(record, resp, dataset, EARNINGS_EVENTS)
    if row is None:
        return None, symbol or "?", problem
    event_date = row.pop("_date")
    values = {ours: _number(record.get(theirs)) for theirs, ours in _F_EARNINGS.items()}
    return row | {"symbol": symbol, "event_date": event_date, **values,
                  "currency": market_of(symbol)[1] if any(v is not None for v in values.values()) else None,
                  "provider_last_updated": _iso_date(record.get(_F_LAST_UPDATED))}, symbol, None


# ── collapsing and numbering ─────────────────────────────────────────────────
def _content(row: Mapping[str, Any]) -> tuple[Any, ...]:
    return tuple((k, row[k]) for k in sorted(row) if k not in _PROVENANCE_FREE)


def _order(row: Mapping[str, Any]) -> tuple[Any, ...]:
    # empty first, then by value; None and a value never compare directly
    return tuple((row[k] is not None, row[k] if row[k] is not None else 0) for k in _ORDER_FIELDS)


def _collapse(rows: list[dict[str, Any]], report: CurateReport) -> list[dict[str, Any]]:
    """Exact duplicates (all mapped fields equal) -> one row, the one with the smallest raw_ref."""
    kept: dict[tuple[Any, ...], dict[str, Any]] = {}
    for row in sorted(rows, key=lambda r: r["raw_ref"]):
        content = _content(row)
        if content in kept:
            report.duplicates_collapsed += 1
            if len(report.duplicate_examples) < EXAMPLES:
                when = row.get("ex_date") or row.get("event_date")
                report.duplicate_examples.append(f"{row['instrument_id']} {row.get('action_type', '')} {when}".replace("  ", " "))
            continue
        kept[content] = row
    return list(kept.values())


def number_actions(rows: list[dict[str, Any]], report: CurateReport) -> list[dict[str, Any]]:
    """Give every corporate-action row its ``action_seq`` (ADR-054)."""
    groups: dict[tuple[str, str, date], list[dict[str, Any]]] = {}
    for row in _collapse(rows, report):
        groups.setdefault((row["instrument_id"], row["action_type"], row["ex_date"]), []).append(row)
    out = []
    for key in sorted(groups):
        for seq, row in enumerate(sorted(groups[key], key=_order)):
            row["action_seq"] = seq
            out.append(row)
            if seq:
                report.same_day_multiples += 1
                if len(report.same_day_examples) < EXAMPLES:
                    if row["cash_amount"] is not None:
                        detail = f"cash {row['cash_amount']}"
                    elif row["ratio_numerator"] is not None:
                        detail = f"{row['ratio_numerator']:g}:{row['ratio_denominator']:g}"
                    else:
                        detail = f"price_factor {row['price_factor']:.6g}"
                    report.same_day_examples.append(f"{key[0]} {key[1]} {key[2]} seq {seq}: {detail}")
    return out


def _earnings_rank(row: Mapping[str, Any]) -> tuple[Any, ...]:
    updated = row["provider_last_updated"]
    filled = sum(row[c] is not None for c in _F_EARNINGS.values())
    # higher is better for the first two; smallest raw_ref wins a full tie (sorted last -> negate by sort order)
    return (updated is not None, updated or date.min, filled)


def pick_earnings(rows: list[dict[str, Any]], report: CurateReport) -> list[dict[str, Any]]:
    groups: dict[tuple[str, date], list[dict[str, Any]]] = {}
    for row in _collapse(rows, report):
        groups.setdefault((row["instrument_id"], row["event_date"]), []).append(row)
    out = []
    for key in sorted(groups):
        group = sorted(groups[key], key=lambda r: r["raw_ref"])
        best = max(group, key=_earnings_rank)  # max keeps the first of equals, i.e. the smallest raw_ref
        out.append(best)
        for other in group:
            if other is best:
                continue
            report.same_date_conflicts += 1
            if len(report.conflict_examples) < EXAMPLES:
                report.conflict_examples.append(
                    f"{key[0]} {key[1]}: kept {best['symbol']} eps {best['eps_actual']} (updated "
                    f"{best['provider_last_updated']}), dropped {other['symbol']} eps {other['eps_actual']} "
                    f"(updated {other['provider_last_updated']})")
    return out


# ── the curate function ──────────────────────────────────────────────────────
RowFn = Callable[[Mapping[str, Any], LandedResponse, str], tuple[dict[str, Any] | None, str, str | None]]


def _row_fn(dataset: str) -> tuple[RowFn, TableSpec]:
    if dataset in SPLIT_DATASETS:
        return split_row, CORPORATE_ACTIONS
    if dataset in DIVIDEND_DATASETS:
        return dividend_row, CORPORATE_ACTIONS
    if dataset == EARNINGS:
        return earnings_row, EARNINGS_EVENTS
    raise ValueError(f"no action curator for dataset {dataset!r}")


def map_dataset(dataset: str, responses: Iterable[LandedResponse], resolver: InstrumentResolver
                ) -> tuple[dict[str, list[dict[str, Any]]], CurateReport]:
    """Map every response of one ingest to ``{market=<M>/part-0.parquet: rows}`` plus a report.

    Rows are checked with ``validate_rows`` file by file; a problem raises
    ``ReferenceTableError`` and nothing is returned.
    """
    row_fn, spec = _row_fn(dataset)
    report = CurateReport(dataset)
    by_market: dict[str, list[dict[str, Any]]] = {}
    for resp in responses:
        report.responses += 1
        for number, record in enumerate(resp.records):
            report.records += 1
            row, symbol, problem = row_fn(record, resp, dataset)
            if row is None:
                report.drop(problem or "unusable", f"{symbol} {resp.raw_ref} record {number}")
                continue
            on = row.get("ex_date") or row.get("event_date")
            instrument_id = resolver.resolve(symbol, on=on, key=resolver_key(symbol))
            if instrument_id is None:
                report.unresolved_rows += 1
                report.unresolved_symbols[symbol] += 1
                continue
            row["instrument_id"] = instrument_id
            by_market.setdefault(market_of(symbol)[0], []).append(row)
    out: dict[str, list[dict[str, Any]]] = {}
    columns = spec.column_names()
    for market in sorted(by_market):
        rows = by_market[market]
        rows = pick_earnings(rows, report) if spec is EARNINGS_EVENTS else number_actions(rows, report)
        if spec is EARNINGS_EVENTS:
            rows.sort(key=lambda r: (r["instrument_id"], r["event_date"]))
        else:
            rows.sort(key=lambda r: (r["instrument_id"], r["ex_date"], r["action_type"], r["action_seq"]))
        rows = [{name: r.get(name) for name in columns} for r in rows]
        rel = f"market={market}/{DATA_FILE}"
        validate_rows(spec, rows, where=f"dataset={dataset} {rel}")
        out[rel] = rows
        report.stored += len(rows)
        report.by_market[market] += len(rows)
        for r in rows:
            report.by_type[r.get("action_type") or ("REPORTED" if r.get("eps_actual") is not None else "SCHEDULED_OR_NO_ACTUAL")] += 1
    return out, report


def _curator(dataset: str, resolver: InstrumentResolver) -> Curator:
    _, spec = _row_fn(dataset)

    def curate(responses: Iterable[LandedResponse]) -> dict[str, list[dict[str, Any]]]:
        rows, curate.last_report = map_dataset(dataset, responses, resolver)  # promote stores it in _build.json
        return rows

    curate.last_report = None  # type: ignore[attr-defined]
    return Curator(dataset=dataset, lake=spec.lake, table=f"{spec.table}/dataset={dataset}",
                   schema_version=spec.schema_version, version=curator_version(CURATOR_BASE_VERSION, resolver),
                   columns=spec.columns, curate=curate)


def curators(resolver: InstrumentResolver) -> dict[str, Curator]:
    """The five action curators, all mapped through ``resolver``'s instrument build."""
    return {dataset: _curator(dataset, resolver) for dataset in ALL_DATASETS}
