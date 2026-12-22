"""FMP curators for financial statements (stories E11-S1, E11-S3; rules from E15-S1/E15-S2).

Datasets and where their rows go (``reference_tables.FUNDAMENTALS`` gives the row shape;
``reference_tables.fundamentals_file`` the file path inside a build):

    income_statement            (US)  -> lake/fundamentals/dataset=income_statement/…/market=US/statement=income/…
    balance_sheet_statement     (US)  -> …/dataset=balance_sheet_statement/…/statement=balance/…
    cash_flow_statement         (US)  -> …/dataset=cash_flow_statement/…/statement=cashflow/…
    income_statement_in         (NSE) -> …/dataset=income_statement_in/…/market=NSE/statement=income/…
    balance_sheet_statement_in  (NSE) -> …/dataset=balance_sheet_statement_in/…/market=NSE/…
    cash_flow_statement_in      (NSE) -> …/dataset=cash_flow_statement_in/…/market=NSE/…
    income_statement_bulk       (NSE rows only) -> …/dataset=income_statement_bulk/…/market=NSE/statement=income/…

``curators(resolver)`` returns the seven curators, mapped through one instrument-master build and
one set of session rules; both are named in each curator's version, so a new instrument build or a
new calendar gives a new curated build id. A curator is a mapping only: it grants no approval, and
``promote`` still refuses a dataset the registry has not approved. The Indian datasets are meant to
be registered RESEARCH_ONLY; ``fundamentals_loader`` refuses a build that is not backtest-eligible
unless the caller opts in.

Rules of the mapping (FMP field names appear only in this module):

    * One file per (market, statement, frequency, symbol). Frequency comes from FMP's ``period``
      label: FY -> annual, Q1-Q4 -> quarter. A per-symbol response must match the ``period`` it was
      requested with (annual -> FY); a row that does not is not stored and is counted.
    * ``symbol`` (the file's ``symbol=`` directory) is FMP's symbol without the ``.NS`` suffix.
      Rows are joined by ``instrument_id``, which comes from ``InstrumentResolver.resolve(symbol,
      on=period_end)``. A symbol that does not resolve is not stored; it is counted by symbol.
      Two FMP symbols resolving to one instrument: the rows of the second symbol (sorted) are not
      stored, and the collision is counted.
    * ``fiscal_year`` = FMP ``fiscalYear`` as an integer, ``fiscal_period`` = FMP ``period``,
      ``period_end`` = FMP ``date``, ``reported_currency`` = FMP ``reportedCurrency`` (required).
    * ``filing_date`` = FMP ``filingDate`` when it is a valid ISO date. ``accepted_at`` = FMP
      ``acceptedDate`` read in the market's time zone (US Eastern / IST); FMP does not state the
      zone, so the time of day is recorded and never used (doc 11 §4).
    * ``available_at`` and ``available_at_quality`` come from ``pit.derive_available_at`` with
      ``first_seen_at`` = ``retrieved_at`` = the response's retrieval time. US rows can be FILED;
      Indian rows never are (their filing date equals the period end, doc 05 §5): they are
      FIRST_SEEN when our retrieval falls within the reporting window after the period end, else
      ESTIMATED. ANNOUNCED is applied at load time (``announcement_dates``), not here, so a build
      stays a function of one ingest.
    * ``revision`` = 0 and ``first_seen_at`` = this ingest's retrieval time: a build is ONE
      observation. Revisions across builds are numbered by the loader (``pit.number_revisions``).
    * Core line items per statement (an item another statement holds stays empty):
        income   revenue, gross_profit, operating_income, net_income, eps_diluted
        balance  total_assets, total_debt, shareholders_equity (FMP totalStockholdersEquity)
        cashflow operating_cash_flow, capex (FMP capitalExpenditure)
      Every other FMP field goes to ``extra`` (JSON object; numbers as numbers, text as text).
    * ``values_hash`` = ``pit.values_hash`` over the core items, the numbers in ``extra`` and the
      reported currency.
    * Duplicates within one file: rows with equal key and equal ``values_hash`` collapse to one and
      are counted. Rows with an equal key and DIFFERENT values keep the one with the latest
      ``filing_date`` (then ``accepted_at``, then ``raw_ref``) — the later availability, so the
      choice can never make a value usable earlier — and the others are counted and listed.
    * ``income_statement_bulk`` is a global CSV; only ``.NS`` rows are kept (the Indian forward
      capture, doc 10 §3.3). Other rows are counted by suffix. CSV text is read as numbers where it
      parses as one, so the bulk file and the JSON endpoint hash alike for the same values.
    * ``available_at`` is checked to fall after ``period_end``
      (``pit.available_after_period_end_problem``) and every file is checked with
      ``reference_tables.validate_rows`` before it is returned.

As-reported (``financial_statement_full_as_reported``): no curated table. FMP's as-reported
records are XBRL tags with no filing date; storing them would add a second, unordered copy of the
same facts. ``compare_as_reported`` instead checks the standard statements against them on the core
items and reports where they disagree, which is where FMP has replaced the originally reported value
(the restatement gap doc 11 §5 says as-reported narrows for US data from 2009).

Standard library only at import.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
import json
import math
from pathlib import Path
import re
from typing import Any
from zoneinfo import ZoneInfo

from backtesting import pit
from backtesting.instrument_resolver import InstrumentResolver, curator_version
from backtesting.providers.promote import Curator
from backtesting.providers.validate import LandedResponse
from backtesting.reference_tables import (
    CORE_LINE_ITEMS,
    FUNDAMENTALS,
    ReferenceTableError,
    fundamentals_file,
    validate_rows,
)

PROVIDER = "fmp"
CURATOR_BASE_VERSION = "1"
_REPO = Path(__file__).resolve().parents[4]

INCOME, BALANCE, CASHFLOW = "income", "balance", "cashflow"
US_DATASETS = {"income_statement": INCOME, "balance_sheet_statement": BALANCE, "cash_flow_statement": CASHFLOW}
IN_DATASETS = {"income_statement_in": INCOME, "balance_sheet_statement_in": BALANCE,
               "cash_flow_statement_in": CASHFLOW}
BULK_DATASETS = {"income_statement_bulk": INCOME}
ALL_DATASETS = (*US_DATASETS, *IN_DATASETS, *BULK_DATASETS)
AS_REPORTED = "financial_statement_full_as_reported"

# FMP field names — the only place they are written.
_F_SYMBOL, _F_DATE, _F_CURRENCY = "symbol", "date", "reportedCurrency"
_F_FILING, _F_ACCEPTED, _F_FY, _F_PERIOD = "filingDate", "acceptedDate", "fiscalYear", "period"
_META_FIELDS = (_F_SYMBOL, _F_DATE, _F_CURRENCY, _F_FILING, _F_ACCEPTED, _F_FY, _F_PERIOD)
CORE_FIELDS: Mapping[str, Mapping[str, str]] = {  # statement -> {FMP field: our line item}
    INCOME: {"revenue": "revenue", "grossProfit": "gross_profit", "operatingIncome": "operating_income",
             "netIncome": "net_income", "epsDiluted": "eps_diluted"},
    BALANCE: {"totalAssets": "total_assets", "totalDebt": "total_debt",
              "totalStockholdersEquity": "shareholders_equity"},
    CASHFLOW: {"operatingCashFlow": "operating_cash_flow", "capitalExpenditure": "capex"},
}
_REQUEST_PERIOD = {"annual": pit.ANNUAL, "quarter": pit.QUARTER}

_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_INT_RE = re.compile(r"^-?\d+$")
_FLOAT_RE = re.compile(r"^-?(\d+\.?\d*|\.\d+)([eE][-+]?\d+)?$")
_TZ = {pit.US: ZoneInfo("America/New_York"), pit.NSE: ZoneInfo("Asia/Kolkata")}
EXAMPLES = 20


# ── small parsers ────────────────────────────────────────────────────────────
def _iso_date(value: Any) -> date | None:
    if not isinstance(value, str) or not _ISO_DATE_RE.match(value.strip()):
        return None
    try:
        return date.fromisoformat(value.strip())
    except ValueError:
        return None


def _accepted(value: Any, market: str) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        moment = datetime.fromisoformat(value.strip())
    except ValueError:
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=_TZ[market])


def _number(value: Any) -> int | float | None:
    """A finite number (JSON number, or CSV text that parses as one), else None."""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, str):
        text = value.strip()
        if _INT_RE.match(text):
            return int(text)
        if _FLOAT_RE.match(text):
            out = float(text)
            return out if math.isfinite(out) else None
    return None


_TEXT_FIELDS = frozenset({"cik", "link", "finalLink"})  # identifiers and URLs: text even when they look numeric


def _extra_value(key: str, value: Any, *, csv_text: bool) -> Any:
    """What ``extra`` keeps for one field. JSON values keep their JSON type (a number stays a number,
    text stays text — FMP's ``cik`` is text). In the CSV bulk file every value is text, so a value
    that parses as a number is read as one, except the identifier fields in ``_TEXT_FIELDS``."""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return _number(value)
    if isinstance(value, str):
        if not value.strip():
            return None
        if csv_text and key not in _TEXT_FIELDS:
            number = _number(value)
            if number is not None:
                return number
        return value
    return None


def _fiscal_year(value: Any) -> int | None:
    number = _number(value)
    return int(number) if number is not None and float(number).is_integer() else None


def lake_symbol(fmp_symbol: str, market: str) -> str:
    return fmp_symbol[:-3] if market == pit.NSE and fmp_symbol.upper().endswith(".NS") else fmp_symbol


# ── the report ───────────────────────────────────────────────────────────────
@dataclass
class CurateReport:
    """What one curate run kept, dropped and why. Counts are rows unless named otherwise."""

    dataset: str
    responses: int = 0
    records: int = 0
    stored: int = 0
    files: int = 0
    unresolved_rows: int = 0
    unresolved_symbols: Counter = field(default_factory=Counter)
    skipped_by_suffix: Counter = field(default_factory=Counter)  # bulk: rows outside the market
    unusable: Counter = field(default_factory=Counter)
    unusable_examples: list[str] = field(default_factory=list)
    duplicates_collapsed: int = 0
    conflicts_dropped: int = 0
    conflict_examples: list[str] = field(default_factory=list)
    instrument_collisions: list[str] = field(default_factory=list)
    by_quality: Counter = field(default_factory=Counter)
    by_year_quality: dict[int, Counter] = field(default_factory=lambda: defaultdict(Counter))  # period_end year
    by_freq: Counter = field(default_factory=Counter)
    filing_lag_days: list[int] = field(default_factory=list)  # FILED rows: filing_date - period_end
    first_seen_lag_days: list[int] = field(default_factory=list)  # FIRST_SEEN rows: first seen - period_end

    def drop(self, reason: str, example: str) -> None:
        self.unusable[reason] += 1
        if len(self.unusable_examples) < EXAMPLES:
            self.unusable_examples.append(f"{reason}: {example}")

    def as_dict(self) -> dict[str, Any]:
        def median(values: list[int]) -> float | None:
            if not values:
                return None
            ordered = sorted(values)
            mid = len(ordered) // 2
            return float(ordered[mid]) if len(ordered) % 2 else (ordered[mid - 1] + ordered[mid]) / 2

        return {
            "dataset": self.dataset, "responses": self.responses, "records": self.records,
            "stored": self.stored, "files": self.files,
            "unresolved_rows": self.unresolved_rows, "unresolved_symbols": len(self.unresolved_symbols),
            "unresolved_symbol_list": sorted(self.unresolved_symbols),
            "skipped_by_suffix": dict(sorted(self.skipped_by_suffix.items())),
            "unusable": dict(sorted(self.unusable.items())), "unusable_examples": self.unusable_examples,
            "duplicates_collapsed": self.duplicates_collapsed, "conflicts_dropped": self.conflicts_dropped,
            "conflict_examples": self.conflict_examples, "instrument_collisions": self.instrument_collisions,
            "by_quality": dict(sorted(self.by_quality.items())), "by_freq": dict(sorted(self.by_freq.items())),
            "by_year_quality": {str(y): dict(sorted(c.items())) for y, c in sorted(self.by_year_quality.items())},
            "median_filing_lag_days": median(self.filing_lag_days),
            "median_first_seen_lag_days": median(self.first_seen_lag_days),
        }


# ── one record -> one row ────────────────────────────────────────────────────
@dataclass(frozen=True)
class StatementSource:
    dataset: str
    statement: str
    market: str
    bulk: bool = False


def source_of(dataset: str) -> StatementSource:
    if dataset in US_DATASETS:
        return StatementSource(dataset, US_DATASETS[dataset], pit.US)
    if dataset in IN_DATASETS:
        return StatementSource(dataset, IN_DATASETS[dataset], pit.NSE)
    if dataset in BULK_DATASETS:
        return StatementSource(dataset, BULK_DATASETS[dataset], pit.NSE, bulk=True)
    raise ReferenceTableError(f"{dataset!r} is not a statement dataset this module maps")


def statement_row(record: Mapping[str, Any], resp: LandedResponse, src: StatementSource,
                  sessions: pit.Sessions) -> tuple[dict[str, Any] | None, str, str | None]:
    """(row without instrument_id, freq, problem). The row has ``_fmp_symbol`` for the caller."""
    symbol = record.get(_F_SYMBOL)
    if not isinstance(symbol, str) or not symbol.strip():
        symbol = resp.params.get("symbol")
    if not isinstance(symbol, str) or not symbol.strip():
        return None, "", "no symbol"
    symbol = symbol.strip()
    period_end = _iso_date(record.get(_F_DATE))
    if period_end is None:
        return None, "", "no valid period end (date)"
    label = record.get(_F_PERIOD)
    try:
        freq = pit.freq_of_period(str(label or ""))
    except pit.PitError:
        return None, "", f"period label {label!r} is not FY or Q1-Q4"
    wanted = _REQUEST_PERIOD.get(str(resp.params.get("period", "")))
    if not src.bulk and wanted is not None and wanted != freq:
        return None, freq, f"period label {label!r} does not match the requested period"
    fiscal_year = _fiscal_year(record.get(_F_FY))
    if fiscal_year is None:
        return None, freq, "no integer fiscal year"
    currency = record.get(_F_CURRENCY)
    if not isinstance(currency, str) or not currency.strip():
        return None, freq, "no reported currency"

    mapping = CORE_FIELDS[src.statement]
    row: dict[str, Any] = dict.fromkeys(CORE_LINE_ITEMS)
    for theirs, ours in mapping.items():
        number = _number(record.get(theirs))
        row[ours] = float(number) if number is not None else None
    extra = {}
    for key, value in record.items():
        if key in _META_FIELDS or key in mapping:
            continue
        kept = _extra_value(key, value, csv_text=src.bulk)
        if kept is not None:
            extra[key] = kept
    filing_date = _iso_date(record.get(_F_FILING))
    avail = pit.derive_available_at(market=src.market, freq=freq, period_end=period_end, filing_date=filing_date,
                                    first_seen_at=resp.retrieved_at, sessions=sessions)
    row.update({
        "symbol": lake_symbol(symbol, src.market),
        "fiscal_year": fiscal_year,
        "fiscal_period": str(label).strip().upper(),
        "period_end": period_end,
        "reported_currency": currency.strip(),
        "filing_date": filing_date,
        "accepted_at": _accepted(record.get(_F_ACCEPTED), src.market),
        "available_at": avail.available_at,
        "available_at_quality": avail.quality,
        "first_seen_at": resp.retrieved_at,
        "revision": 0,
        "extra": json.dumps(extra, sort_keys=True, separators=(",", ":")),
        "provider": PROVIDER,
        "provider_dataset": src.dataset,
        "schema_version": FUNDAMENTALS.schema_version,
        "raw_ref": resp.raw_ref,
        "retrieved_at": resp.retrieved_at,
    })
    row["values_hash"] = pit.values_hash(row, CORE_LINE_ITEMS)
    row["_fmp_symbol"] = symbol
    return row, freq, None


# ── duplicates ───────────────────────────────────────────────────────────────
_KEY = FUNDAMENTALS.key


def _rank(row: Mapping[str, Any]) -> tuple[Any, ...]:
    return (row["filing_date"] or date.min, row["accepted_at"] or datetime.min.replace(tzinfo=ZoneInfo("UTC")),
            row["raw_ref"])


def dedupe(rows: Sequence[dict[str, Any]], report: CurateReport) -> list[dict[str, Any]]:
    """One row per key: exact copies collapse, different copies keep the latest filing."""
    by_key: dict[tuple[Any, ...], dict[str, Any]] = {}
    for row in rows:
        key = tuple(row[k] for k in _KEY)
        held = by_key.get(key)
        if held is None:
            by_key[key] = row
        elif held["values_hash"] == row["values_hash"] and held["filing_date"] == row["filing_date"]:
            report.duplicates_collapsed += 1
            if _rank(row) < _rank(held):
                by_key[key] = row
        else:
            report.conflicts_dropped += 1
            keep, lose = (row, held) if _rank(row) > _rank(held) else (held, row)
            by_key[key] = keep
            if len(report.conflict_examples) < EXAMPLES:
                report.conflict_examples.append(
                    f"{keep['symbol']} {keep['fiscal_period']} {keep['period_end']}: kept filing {keep['filing_date']}, "
                    f"dropped filing {lose['filing_date']} ({lose['raw_ref']})")
    return sorted(by_key.values(), key=lambda r: (r["period_end"], r["fiscal_year"], r["fiscal_period"]))


# ── one ingest -> files ──────────────────────────────────────────────────────
def map_dataset(dataset: str, responses: Iterable[LandedResponse], resolver: InstrumentResolver, *,
                sessions: pit.Sessions) -> tuple[dict[str, list[dict[str, Any]]], CurateReport]:
    """Map every response of one ingest to ``{fundamentals_file(...): rows}`` plus a report.

    Responses are read one at a time; only the mapped rows are held. Each file is checked with
    ``validate_rows`` (and the available-after-period-end rule); a problem raises.
    """
    src = source_of(dataset)
    report = CurateReport(dataset)
    grouped: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)  # (freq, fmp symbol) -> rows
    owner: dict[str, str] = {}  # instrument_id -> fmp symbol that claimed it first (sorted below)
    for resp in responses:
        report.responses += 1
        for number, record in enumerate(resp.records):
            report.records += 1
            if src.bulk:
                symbol = str(record.get(_F_SYMBOL) or "").strip()
                if not symbol.upper().endswith(".NS"):
                    suffix = symbol.rsplit(".", 1)[1].upper() if "." in symbol else "(none)"
                    report.skipped_by_suffix[suffix] += 1
                    continue
            row, freq, problem = statement_row(record, resp, src, sessions)
            if row is None:
                report.drop(problem or "unusable", f"{resp.raw_ref} record {number}")
                continue
            fmp_symbol = row.pop("_fmp_symbol")
            instrument = resolver.resolve(fmp_symbol, on=row["period_end"], key="fmp")
            if instrument is None:
                report.unresolved_rows += 1
                report.unresolved_symbols[fmp_symbol] += 1
                continue
            row["instrument_id"] = instrument
            grouped[(freq, fmp_symbol)].append(row)

    out: dict[str, list[dict[str, Any]]] = {}
    for (freq, fmp_symbol), rows in sorted(grouped.items(), key=lambda kv: (kv[0][1], kv[0][0])):
        instrument = rows[0]["instrument_id"]
        claimed = owner.setdefault(f"{instrument}|{freq}", fmp_symbol)
        if claimed != fmp_symbol:
            report.instrument_collisions.append(f"{fmp_symbol} and {claimed} both resolve to {instrument} ({freq}); "
                                                f"{len(rows)} row(s) of {fmp_symbol} not stored")
            continue
        kept = dedupe(rows, report)
        rel = fundamentals_file(src.market, src.statement, freq, kept[0]["symbol"])
        for row in kept:
            problem = pit.available_after_period_end_problem(row)
            if problem:
                raise ReferenceTableError(f"dataset={dataset} {rel}: {problem}")
        if rel in out:
            raise ReferenceTableError(f"dataset={dataset}: two FMP symbols map to the file {rel}")
        validate_rows(FUNDAMENTALS, kept, where=f"dataset={dataset} {rel}")
        out[rel] = kept
        report.files += 1
        report.stored += len(kept)
        report.by_freq[freq] += len(kept)
        for row in kept:
            quality = row["available_at_quality"]
            report.by_quality[quality] += 1
            report.by_year_quality[row["period_end"].year][quality] += 1
            if quality == pit.FILED:
                report.filing_lag_days.append((row["filing_date"] - row["period_end"]).days)
            elif quality == pit.FIRST_SEEN:
                report.first_seen_lag_days.append(
                    (pit.local_date(src.market, row["first_seen_at"]) - row["period_end"]).days)
    return out, report


# ── curators ─────────────────────────────────────────────────────────────────
@dataclass
class StatementCurator:
    """Callable curate step that keeps the report of its last run (for previews and evidence)."""

    dataset: str
    resolver: InstrumentResolver
    sessions: pit.Sessions
    last_report: CurateReport | None = None

    def __call__(self, responses: Iterable[LandedResponse]) -> dict[str, list[dict[str, Any]]]:
        rows, self.last_report = map_dataset(self.dataset, responses, self.resolver, sessions=self.sessions)
        return rows


def default_sessions(market: str) -> pit.Sessions:
    """US: the weekday rule (no US calendar in the repository). NSE: the repository's calendar."""
    if market == pit.NSE:
        return pit.nse_calendar_sessions(_REPO)
    return pit.WeekdaySessions()


def curators(resolver: InstrumentResolver, *, sessions: Mapping[str, pit.Sessions] | None = None
             ) -> dict[str, Curator]:
    """The seven statement curators, all mapped through ``resolver``'s instrument build.

    ``sessions`` maps market -> ``pit.Sessions``; by default the NSE calendar is loaded from the
    repository (fail closed: an unreadable calendar raises).
    """
    chosen = dict(sessions or {})
    for market in (pit.US, pit.NSE):
        if market not in chosen:
            chosen[market] = default_sessions(market)
    out = {}
    for dataset in ALL_DATASETS:
        src = source_of(dataset)
        rule = chosen[src.market]
        version = f"{curator_version(CURATOR_BASE_VERSION, resolver)}+sessions={rule.name}"
        out[dataset] = Curator(dataset=dataset, lake=FUNDAMENTALS.lake, table=f"{FUNDAMENTALS.table}/dataset={dataset}",
                               schema_version=FUNDAMENTALS.schema_version, version=version,
                               columns=FUNDAMENTALS.columns,
                               curate=StatementCurator(dataset, resolver, rule))
    return out


# ── as-reported check (E11-S1) ───────────────────────────────────────────────
# Our line item -> XBRL tags (lower-case, as FMP's ``data`` object gives them), first present wins.
AS_REPORTED_TAGS: Mapping[str, tuple[str, ...]] = {
    # The contract-revenue tags first: some filers use "Revenues" for a sub-total (AAPL FY2020: 365 M).
    "revenue": ("revenuefromcontractwithcustomerexcludingassessedtax", "salesrevenuenet",
                "revenuefromcontractwithcustomerincludingassessedtax", "salesrevenuegoodsnet", "revenues"),
    "gross_profit": ("grossprofit",),
    "operating_income": ("operatingincomeloss",),
    "net_income": ("netincomeloss", "profitloss"),
    "eps_diluted": ("earningspersharediluted", "earningspersharebasicanddiluted"),
    "total_assets": ("assets",),
    "shareholders_equity": ("stockholdersequity",),
    "operating_cash_flow": ("netcashprovidedbyusedinoperatingactivities",
                            "netcashprovidedbyusedinoperatingactivitiescontinuingoperations"),
}
_AS_REPORTED_DATA = "data"
AGREE_REL_TOL = 0.005  # 0.5 %: rounding and units differences are not restatements


@dataclass
class AsReportedComparison:
    pairs: int = 0  # (symbol, fiscal year) annual periods present in both
    only_standard: int = 0
    only_as_reported: int = 0
    by_item: dict[str, Counter] = field(default_factory=lambda: defaultdict(Counter))  # item -> agree/differ/split_ratio/missing
    by_year: dict[int, Counter] = field(default_factory=lambda: defaultdict(Counter))  # period_end year -> agree/differ
    differences: list[dict[str, Any]] = field(default_factory=list)

    def as_dict(self, examples: int = 40) -> dict[str, Any]:
        return {"pairs": self.pairs, "only_standard": self.only_standard, "only_as_reported": self.only_as_reported,
                "by_item": {k: dict(v) for k, v in sorted(self.by_item.items())},
                "by_year": {str(k): dict(v) for k, v in sorted(self.by_year.items())},
                "difference_examples": self.differences[:examples], "differences": len(self.differences)}


PER_SHARE_ITEMS = ("eps_diluted",)


def _split_ratio(standard: float, reported: float) -> bool:
    """reported / standard is (within 1 %) a whole number >= 2: the standard value was restated for later
    splits, not for an accounting change."""
    if standard == 0 or reported == 0 or (standard > 0) != (reported > 0):
        return False
    ratio = reported / standard
    return ratio >= 1.98 and abs(ratio - round(ratio)) <= 0.01 * ratio


def _agree(a: float, b: float) -> bool:
    if a == b:
        return True
    scale = max(abs(a), abs(b))
    return scale > 0 and abs(a - b) / scale <= AGREE_REL_TOL


def compare_as_reported(standard: Iterable[Mapping[str, Any]], as_reported: Iterable[LandedResponse]
                        ) -> AsReportedComparison:
    """Standard annual rows (curated FUNDAMENTALS rows, any statement, keyed by FMP symbol in
    ``symbol`` and ``period_end``) against FMP's as-reported annual records.

    Items present on both sides are compared within ``AGREE_REL_TOL``. A difference is where FMP's
    standard statement no longer shows what the 10-K reported — a restatement our own pulls cannot see.
    """
    std: dict[tuple[str, date], dict[str, float]] = defaultdict(dict)
    for row in standard:
        if row.get("fiscal_period") != "FY":
            continue
        for item in AS_REPORTED_TAGS:
            if row.get(item) is not None:
                std[(row["symbol"], row["period_end"])][item] = float(row[item])
    out = AsReportedComparison()
    seen: set[tuple[str, date]] = set()
    for resp in as_reported:
        for record in resp.records:
            symbol, period_end = record.get(_F_SYMBOL), _iso_date(record.get(_F_DATE))
            data = record.get(_AS_REPORTED_DATA)
            if not isinstance(symbol, str) or period_end is None or not isinstance(data, dict):
                continue
            if str(record.get(_F_PERIOD, "")).upper() != "FY":
                continue
            key = (symbol, period_end)
            if key in seen:
                continue
            seen.add(key)
            if key not in std:
                out.only_as_reported += 1
                continue
            out.pairs += 1
            for item, tags in AS_REPORTED_TAGS.items():
                reported = next((_number(data[t]) for t in tags if _number(data.get(t)) is not None), None)
                standard_value = std[key].get(item)
                if reported is None or standard_value is None:
                    out.by_item[item]["missing"] += 1
                    continue
                if _agree(standard_value, float(reported)):
                    out.by_item[item]["agree"] += 1
                    out.by_year[period_end.year]["agree"] += 1
                elif item in PER_SHARE_ITEMS and _split_ratio(standard_value, float(reported)):
                    out.by_item[item]["split_ratio"] += 1  # FMP's standard per-share values are split-adjusted
                else:
                    out.by_item[item]["differ"] += 1
                    out.by_year[period_end.year]["differ"] += 1
                    out.differences.append({"symbol": symbol, "period_end": period_end.isoformat(), "item": item,
                                            "standard": standard_value, "as_reported": float(reported)})
    out.only_standard = len(set(std) - seen)
    return out
