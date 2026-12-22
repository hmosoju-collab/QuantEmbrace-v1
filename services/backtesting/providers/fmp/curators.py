"""FMP curators: the mapping from a landed FMP dataset to a curated lake table.

Story E09-S5 built the gate and the build machinery (``providers/promote.py``); each
dataset's mapping to the canonical model (docs/fmp/08) arrives with its own story.
Until a curator is registered here, ``promote`` refuses that dataset even when the
registry approves it. A curator is a mapping only: it grants no approval, and
``promote`` still refuses a dataset the registry has not approved.

Registered:

    profile_bulk -> lake/reference/fmp_profiles   (story E12-S1)
        One row per FMP symbol: identity and classification as FMP states them. It is
        a provider's view kept beside our own; the instrument master reads it and
        decides, row by row, what it accepts (``instrument_enrichment.py``).

        Rules of the mapping:
          * column names are ours; FMP's field names appear only in this module
          * an empty value is stored as null, never as ""
          * ``isin`` is filled only when the value passes the format and check-digit
            test; ``isin_as_given`` keeps exactly what FMP sent, so nothing is lost
          * ``ipo_date`` is FMP's claim (unreliable for Indian names, docs/fmp/05 §10);
            a value that is not YYYY-MM-DD is stored as null
          * a flag is true or false only when FMP said exactly that, else null
          * current values (price, market cap, beta, volume, description, address …)
            are not reference data and are not carried
          * a symbol that appears twice makes the whole build refuse: a table keyed by
            symbol must never hold two answers for one symbol

To add one: define a ``promote.Curator`` and register it under its dataset name.
Provider field names belong in this module and nowhere downstream.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from datetime import date
import re
from typing import Any

from backtesting.instrument_master import isin_is_valid
from backtesting.providers.promote import Column, Curator
from backtesting.providers.registry import PromotionRefused
from backtesting.providers.validate import LandedResponse

PROFILE_BULK = "profile_bulk"
PROFILES_LAKE = "lake"
PROFILES_TABLE = "reference/fmp_profiles"
PROFILES_FILE = "part-0.parquet"

PROFILE_COLUMNS: tuple[Column, ...] = (
    Column("fmp_symbol", "string", nullable=False),
    Column("isin", "string"),  # only when it passes isin_is_valid
    Column("isin_as_given", "string"),  # exactly what FMP sent
    Column("company_name", "string"),
    Column("exchange", "string"),
    Column("exchange_full_name", "string"),
    Column("currency", "string"),
    Column("country", "string"),
    Column("sector", "string"),
    Column("industry", "string"),
    Column("ipo_date", "date"),
    Column("is_etf", "bool"),
    Column("is_fund", "bool"),
    Column("is_adr", "bool"),
    Column("is_actively_trading", "bool"),
    Column("cik", "string"),
    Column("cusip", "string"),
)

# FMP field -> our column. The only place FMP's names for these fields are written.
_TEXT_FIELDS = {
    "companyName": "company_name",
    "exchange": "exchange",
    "exchangeFullName": "exchange_full_name",
    "currency": "currency",
    "country": "country",
    "sector": "sector",
    "industry": "industry",
    "cik": "cik",
    "cusip": "cusip",
}
_FLAG_FIELDS = {
    "isEtf": "is_etf",
    "isFund": "is_fund",
    "isAdr": "is_adr",
    "isActivelyTrading": "is_actively_trading",
}
_SYMBOL_FIELD, _ISIN_FIELD, _IPO_FIELD = "symbol", "isin", "ipoDate"
_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_FLAGS = {"true": True, "false": False}


def _text(value: Any) -> str | None:
    """The value as sent, or None when it is absent or blank."""
    if value is None:
        return None
    text = value if isinstance(value, str) else str(value)
    return text if text.strip() else None


def _flag(value: Any) -> bool | None:
    if isinstance(value, bool):
        return value
    return _FLAGS.get(value) if isinstance(value, str) else None


def _iso_date(value: Any) -> date | None:
    if not isinstance(value, str) or not _ISO_DATE_RE.match(value):
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def profile_row(record: Mapping[str, Any], resp: LandedResponse) -> dict[str, Any]:
    """One FMP profile record as one row of ``reference/fmp_profiles``."""
    as_given = _text(record.get(_ISIN_FIELD))
    row: dict[str, Any] = {
        "fmp_symbol": _text(record.get(_SYMBOL_FIELD)),
        "isin": as_given if as_given is not None and isin_is_valid(as_given) else None,
        "isin_as_given": as_given,
    }
    row.update({ours: _text(record.get(theirs)) for theirs, ours in _TEXT_FIELDS.items()})
    row["ipo_date"] = _iso_date(record.get(_IPO_FIELD))
    row.update({ours: _flag(record.get(theirs)) for theirs, ours in _FLAG_FIELDS.items()})
    row["raw_ref"] = resp.raw_ref
    row["retrieved_at"] = resp.retrieved_at
    return row


def curate_profiles(responses: Iterable[LandedResponse]) -> dict[str, list[dict[str, Any]]]:
    """Every part of the bulk profile list as one file, ordered by symbol.

    Responses are read one at a time, so only one part is held in memory besides the rows.
    """
    rows: list[dict[str, Any]] = []
    seen: dict[str, str] = {}
    for resp in responses:
        for number, record in enumerate(resp.records):
            row = profile_row(record, resp)
            symbol = row["fmp_symbol"]
            if symbol is None:
                raise PromotionRefused(f"{resp.raw_ref} record {number}: a profile has no symbol. "
                                       "Nothing was written.")
            if symbol in seen:
                raise PromotionRefused(
                    f"FMP symbol {symbol!r} appears twice ({seen[symbol]} and {resp.raw_ref}); a table keyed "
                    "by symbol cannot hold both. Nothing was written.")
            seen[symbol] = resp.raw_ref
            rows.append(row)
    rows.sort(key=lambda r: r["fmp_symbol"])
    return {PROFILES_FILE: rows}


PROFILES = Curator(
    dataset=PROFILE_BULK,
    lake=PROFILES_LAKE,
    table=PROFILES_TABLE,
    schema_version=1,
    version="1",
    columns=PROFILE_COLUMNS,
    curate=curate_profiles,
)

# Curators that need no instrument master.
CURATORS: dict[str, Curator] = {PROFILE_BULK: PROFILES}

# The other curators map FMP symbols to our instrument ids, so each is built from an
# ``InstrumentResolver`` over one instrument-master build, and that build's id is part
# of the curator's version (and so of every build id it writes).
_RESOLVED_MODULES = ("curators_reference", "curators_actions", "curators_fundamentals", "curators_prices")


def all_curators(resolver: Any, *, names_only: bool = False) -> dict[str, Curator]:
    """Every registered FMP curator, the resolver-bound ones built over ``resolver``.

    ``names_only``: the curators are built only to be listed, so the statement curators get
    a placeholder trading calendar instead of loading the NSE one (which needs ``qe`` and
    pandas, absent on the bare interpreter that runs plan, fetch and validate). Never use
    such curators to curate."""
    import importlib

    out: dict[str, Curator] = dict(CURATORS)
    for name in _RESOLVED_MODULES:
        module = importlib.import_module(f"backtesting.providers.fmp.{name}")
        if names_only and name == "curators_fundamentals":
            from backtesting import pit

            part = module.curators(resolver, sessions={pit.US: pit.WeekdaySessions(),
                                                       pit.NSE: pit.WeekdaySessions()})
        else:
            part = module.curators(resolver)
        clash = sorted(set(part) & set(out))
        if clash:
            raise ValueError(f"{name} registers curators that already exist: {clash}")
        for dataset, curator in part.items():
            if curator.dataset != dataset:
                raise ValueError(f"{name} registers a curator for {curator.dataset!r} under {dataset!r}")
        out.update(part)
    return out


def curator_names() -> frozenset[str]:
    """The datasets that have a curator (no instrument master is read)."""
    from backtesting.instrument_resolver import InstrumentResolver

    return frozenset(all_curators(InstrumentResolver.from_rows([], build_id="names-only"), names_only=True))


class LakeCurators(Mapping[str, Curator]):
    """The curators for one data root, built on first use over the NEWEST instrument-master
    build there (or ``instruments_build``). ``profile_bulk`` needs no instrument master.

    Listing names reads nothing; looking up a resolver-bound curator reads the instrument
    master and refuses, with nothing written, when there is none."""

    def __init__(self, data_root: Any, instruments_build: str | None = None):
        self._data_root = data_root
        self._instruments_build = instruments_build
        self._names: frozenset[str] | None = None
        self._bound: dict[str, Curator] | None = None

    def _all_names(self) -> frozenset[str]:
        if self._names is None:
            self._names = curator_names()
        return self._names

    def _load(self) -> dict[str, Curator]:
        if self._bound is None:
            from backtesting.instrument_master import InstrumentMasterError
            from backtesting.instrument_resolver import InstrumentResolver

            if self._data_root is None:
                raise PromotionRefused("this adapter has no data root, so no instrument master to map symbols "
                                       "with; only profile_bulk can be curated. Nothing was written.")
            try:
                resolver = InstrumentResolver.from_lake(self._data_root, self._instruments_build)
            except InstrumentMasterError as exc:
                raise PromotionRefused(f"cannot map symbols: {exc}. Build the instrument master first. "
                                       "Nothing was written.") from None
            self._bound = all_curators(resolver)
        return self._bound

    def __getitem__(self, dataset: str) -> Curator:
        if dataset in CURATORS:
            return CURATORS[dataset]
        if dataset not in self._all_names():
            raise KeyError(dataset)
        return self._load()[dataset]

    def __contains__(self, dataset: object) -> bool:
        return dataset in self._all_names()

    def __iter__(self) -> Any:
        return iter(sorted(self._all_names()))

    def __len__(self) -> int:
        return len(self._all_names())
