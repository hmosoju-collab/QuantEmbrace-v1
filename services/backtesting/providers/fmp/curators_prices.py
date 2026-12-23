"""FMP price curator: US daily bars from ``eod_full`` -> a new lake root (story E10-S1).

    from backtesting.providers.fmp.curators_prices import curators
    CURATORS.update(curators(resolver))          # registration is done in fmp/curators.py

What a promoted build is
------------------------
``promote`` writes ``<data root>/<lake>/<table>/build=<id>/<files>``. This curator uses
``lake = "lake_v2/us-fmp-v1"`` and ``table = "builds"`` and names every file
``ohlcv/market=US/segment=EQ/symbol=<SYM>/interval=1d/year=<YYYY>/part-0.parquet``, so a
build directory has exactly the layout ``qe.data.lake.OhlcvLake`` reads:

    backtest-data/lake_v2/us-fmp-v1/builds/build=<id>/          <- the root qe is pointed at
        ohlcv/market=US/segment=EQ/symbol=AAPL/interval=1d/year=2020/part-0.parquet
        _build.json

Nothing under ``backtest-data/lake`` (the Yahoo-sourced US lake that existing snapshots pin)
or ``lake_v2/nse-cal-v1`` is touched; each FMP ingest that is promoted gives its own build.

Columns
-------
The canonical columns of today's US lake, with the same names and meanings, plus
``instrument_id`` and the provenance columns every curated table carries:

    timestamp     16:00 America/New_York on the session date, stored as UTC (the Yahoo lake
                  stores the same instant with a New York offset; qe converts to the market's
                  time zone before taking the date, so both read the same). Early-close days
                  are stamped 16:00 too, as in the Yahoo lake.
    symbol        the FMP ticker, which for US names is the lake ticker (``BRK-B``)
    isin          null (FMP's daily bars carry none; identity is ``instrument_id``)
    market, segment, interval   "US", "EQ", "1d" (ETFs are EQ, as in the Yahoo lake)
    open, high, low, close      FMP ``historical-price-eod/full`` values as delivered
    adj_close     null: ``eod_full`` has no dividend-adjusted column (see below)
    volume        FMP volume as an integer
    prev_close    the close of the previous bar kept for the same symbol (null on the first)
    delivery_qty, delivery_pct  null (an NSE concept)
    source        "fmp";  trust_level  "MEDIUM" (same label as the Yahoo lake; whether the
                  build may be used is the registry's decision, not this label's)
    instrument_id the instrument master's id for the ticker on that date, or null when the
                  resolver cannot say (never guessed). A symbol whose candidates have dated
                  identity evidence (any DAY-precision row) or several rows is resolved bar by
                  bar; a symbol with one lake-dated or undated row takes that row's id

Adjustment semantics (what the root stores, and how qe should treat it)
-----------------------------------------------------------------------
FMP's ``eod_full`` is SPLIT-adjusted and NOT dividend-adjusted, rounded to two decimals
(docs/fmp/05 §4: AAPL 2007 close 3.01 in ``full`` against 2.52 in ``dividend-adjusted``).
The root stores it unchanged in ``close`` — the same meaning ``close`` has in the Yahoo US
lake, whose ``close`` is also split-adjusted. Consequences for a reader:

    * returns computed from ``close`` are split-correct price returns, without dividends —
      what qe computes from the Yahoo lake today. Total return needs ``adj_close`` (null
      here) or a dividends table; the E10-S1 gate compares total returns with FMP's
      ``eod_dividend_adjusted`` dataset, which this root does not store
    * levels are adjusted for every split up to the INGEST date. Returns are unaffected,
      but a price-level rule (for example "price above $5" on an old date) sees a level the
      market did not show then. A later split changes every earlier level, so a newer ingest
      is a different build, never an edit of this one
    * two-decimal rounding of adjusted prices makes old low-priced bars imprecise (AAPL in
      2007 is quoted to the cent at about $3); the gate report measures the effect on returns

Rows the build refuses or leaves out
------------------------------------
    * refuses the whole build: a record for a symbol other than the one requested, a missing
      or non-positive open/high/low/close, a missing or negative volume, a ticker that cannot
      be a path part
    * two or more bars for one (symbol, date) (FMP sends these within one response): if they
      are identical, one is kept; if they differ, ALL of them are left out — neither is kept,
      since nothing says which is right. Both cases are listed in ``CuratedFiles.report``.
      (Validate still fails such an ingest on ``duplicate_dates``; the curator rule matters
      only if a person decides that check should let a case through.)
    * leaves out: a bar on a date the NYSE session calendar says was closed (weekend or
      holiday; ``exchange_calendars`` XNYS, or the calendar passed in). doc 11 §6 rejects
      bars on non-sessions; the gate report lists every one before anyone approves
    * leaves out: a symbol's bars inside one of ``FMP_SHIFTED_WINDOWS`` when that symbol has a
      Sunday bar inside the window. In the ingest of 2026-12-22 about two-thirds of the
      symbols listed in 1974-01-06 … 1974-04-27 and 1975-02-23 … 1975-04-26 have every bar
      dated one day early (Sunday bars, no Friday bars); the rest are dated correctly. The
      windows are the two emergency daylight-saving periods of the 1970s US energy crisis,
      so a time-zone conversion is the likely cause (my inference). Moving the bars back a
      day would be a guess about provider data; leaving them out is not. The gate report
      counts them
    * leaves out: for a symbol with a DAY-precision (strict) instrument row, a bar on a date that
      no instrument row of the symbol holds (before a listing, after a delisting, between two
      holders of a reused ticker). Nothing says whose bar that is, so it is not stored with a
      null id either; ``report["uncovered_bars_dropped"]`` and ``uncovered_bars_by_symbol``
      count them. A date two rows hold is kept with a null id (``instrument_id`` above)
    * every bar left out is counted in ``CuratedFiles.report`` (closed-day bars, and among them
      the zero-volume weekend/holiday bars; shifted-window bars; duplicate dates; bars no
      instrument row holds)
    * a symbol whose responses hold no rows produces no file

Memory: the result is a lazy mapping (``CuratedFiles``): the bars are held once in compact
form and a file's row dicts are built only when that file is asked for. Today's ``promote``
still builds every file's rows, and a checked copy of each, before writing; for the
2026-12-22 ingest (8.33 million kept bars, 1,191 symbols, 33,991 files) that is about 8.7 GB
of dicts at a measured 520 bytes a row, on a 16 GB machine. Promoting it needs ``promote`` to
check and write one file at a time (docs/fmp/evidence/E10-S1-us-price-gate.md).
"""


from __future__ import annotations

import bisect
from collections.abc import Callable, Iterable, Mapping
from datetime import date, datetime, time
import math
import re
from typing import Any
from zoneinfo import ZoneInfo

from backtesting.instrument_resolver import InstrumentResolver, curator_version
from backtesting.providers.promote import Column, Curator
from backtesting.providers.registry import PromotionRefused
from backtesting.providers.validate import LandedResponse

EOD_FULL = "eod_full"
PRICES_LAKE = "lake_v2/us-fmp-v1"
PRICES_TABLE = "builds"
BASE_VERSION = "4"  # 2: shifted 1974/75 windows left out; 3: conflicting duplicate dates left out;
# 4: strict (DAY) rows resolved per bar date, bars no row holds left out; renamed-in rows reach back to listing
NEW_YORK = ZoneInfo("America/New_York")
CLOSE_TIME = time(16, 0)
SOURCE, TRUST_LEVEL = "fmp", "MEDIUM"
MARKET, SEGMENT, INTERVAL = "US", "EQ", "1d"

# Same names, order and meaning as today's US lake (backtest-data/lake/ohlcv/market=US), plus
# instrument_id. Types are promote's: "timestamp" is timezone-aware and stored as UTC.
PRICE_COLUMNS: tuple[Column, ...] = (
    Column("timestamp", "timestamp", nullable=False),
    Column("symbol", "string", nullable=False),
    Column("isin", "string"),
    Column("market", "string", nullable=False),
    Column("segment", "string", nullable=False),
    Column("interval", "string", nullable=False),
    Column("open", "float64", nullable=False),
    Column("high", "float64", nullable=False),
    Column("low", "float64", nullable=False),
    Column("close", "float64", nullable=False),
    Column("adj_close", "float64"),
    Column("volume", "int64", nullable=False),
    Column("prev_close", "float64"),
    Column("delivery_qty", "float64"),
    Column("delivery_pct", "float64"),
    Column("source", "string", nullable=False),
    Column("trust_level", "string", nullable=False),
    Column("instrument_id", "string"),
)

# FMP field names: written here and nowhere downstream.
_SYMBOL, _DATE = "symbol", "date"
_OHLC = ("open", "high", "low", "close")
_VOLUME = "volume"
_TICKER_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9.\-]{0,23}$")

SessionsFn = Callable[[date, date], set[date]]

# Bars FMP dates one day early (ingest 2026-12-22; see the module docstring). Inclusive.
FMP_SHIFTED_WINDOWS: tuple[tuple[date, date], ...] = (
    (date(1974, 1, 6), date(1974, 4, 27)),
    (date(1975, 2, 23), date(1975, 4, 26)),
)


def in_shifted_window(day: date) -> bool:
    return any(lo <= day <= hi for lo, hi in FMP_SHIFTED_WINDOWS)


def shifted_windows_of(days: Iterable[date]) -> list[tuple[date, date]]:
    """The windows of ``FMP_SHIFTED_WINDOWS`` in which this series has a Sunday bar."""
    sundays = [d for d in days if d.weekday() == 6]
    return [(lo, hi) for lo, hi in FMP_SHIFTED_WINDOWS if any(lo <= d <= hi for d in sundays)]


def xnys_sessions(start: date, end: date) -> set[date]:
    """NYSE sessions in [start, end] from ``exchange_calendars`` (imported only here)."""
    try:
        import exchange_calendars as xcals
    except ImportError:
        raise PromotionRefused(
            "the US price curator needs exchange_calendars for the NYSE session calendar, which this "
            "interpreter does not have. Run promote with the research interpreter. Nothing was written.") from None
    cal = xcals.get_calendar("XNYS", start=min(start, date(1990, 1, 2)).isoformat())
    lo, hi = max(start, cal.first_session.date()), min(end, cal.last_session.date())
    if lo > hi:
        return set()
    return {ts.date() for ts in cal.sessions_in_range(lo.isoformat(), hi.isoformat())}


def file_path(symbol: str, year: int) -> str:
    return f"ohlcv/market={MARKET}/segment={SEGMENT}/symbol={symbol}/interval={INTERVAL}/year={year}/part-0.parquet"


def _price(value: Any, where: str, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0:
        raise PromotionRefused(f"{where}: {name}={value!r} is not a positive number. Nothing was written.")
    return float(value)


def _volume(value: Any, where: str) -> int:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
        raise PromotionRefused(f"{where}: volume={value!r} is not a non-negative number. Nothing was written.")
    return round(value)


def _day(value: Any, where: str) -> date:
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        raise PromotionRefused(f"{where}: date={value!r} is not a date. Nothing was written.") from None


def curate_prices(responses: Iterable[LandedResponse], *, resolver: InstrumentResolver | None,
                  sessions: SessionsFn = xnys_sessions) -> Mapping[str, list[dict[str, Any]]]:
    """Every landed ``eod_full`` response as one file per (symbol, year)."""
    # symbol -> date -> (open, high, low, close, volume, raw_ref, retrieved_at)
    bars: dict[str, dict[date, tuple[Any, ...]]] = {}
    dupes: dict[tuple[str, date], list[tuple[Any, ...]]] = {}
    for resp in responses:
        asked = str(resp.params.get(_SYMBOL, ""))
        if not _TICKER_RE.match(asked):
            raise PromotionRefused(f"{resp.raw_ref}: requested symbol {asked!r} cannot be a lake path part. "
                                   "Nothing was written.")
        series = bars.setdefault(asked, {})
        for number, rec in enumerate(resp.records):
            where = f"{resp.raw_ref} record {number}"
            if rec.get(_SYMBOL) != asked:
                raise PromotionRefused(f"{where}: symbol {rec.get(_SYMBOL)!r} was returned for a request for "
                                       f"{asked!r}. Nothing was written.")
            day = _day(rec.get(_DATE), where)
            o, h, low, c = (_price(rec.get(k), where, k) for k in _OHLC)
            bar = (o, h, low, c, _volume(rec.get(_VOLUME), where), resp.raw_ref, resp.retrieved_at)
            if day in series:
                dupes.setdefault((asked, day), [series[day]]).append(bar)
            series[day] = bar
    # Two or more bars for one (symbol, date): FMP sends these inside a single response (CLL,
    # BNY in the 2026-12-22 ingest). Identical bars are kept once; bars that disagree are ALL
    # left out, since nothing says which is right. Both are counted in ``report``.
    report: dict[str, Any] = {"identical_duplicates_kept_once": [], "conflicting_duplicates_dropped": []}
    for (symbol, day), versions in sorted(dupes.items()):
        entry = f"{symbol} {day} ({len(versions)} bars)"
        if len({v[:5] for v in versions}) == 1:
            report["identical_duplicates_kept_once"].append(entry)
        else:
            report["conflicting_duplicates_dropped"].append(entry)
            del bars[symbol][day]
    all_days = [d for series in bars.values() for d in series]
    if not all_days:
        return CuratedFiles({}, set(), resolver, report=report)
    return CuratedFiles(bars, sessions(min(all_days), max(all_days)), resolver, report=report)


class CuratedFiles(Mapping[str, list[dict[str, Any]]]):
    """``{file path: rows}`` that builds a file's rows only when that file is asked for.

    The bars are held once in compact form; the row dicts of one (symbol, year) file exist only
    while that file is being checked and written, so a promote that writes one file at a time
    never holds the whole table as dicts. Bars on days NYSE was closed are left out here
    (listed in the gate report), and ``prev_close`` is the previous KEPT bar's close.
    """

    def __init__(self, bars: dict[str, dict[date, tuple[Any, ...]]], open_days: set[date],
                 resolver: InstrumentResolver | None, *, report: dict[str, Any] | None = None):
        self._bars = bars
        self._resolver = resolver
        self._kept = {}
        # symbols whose id depends on the bar date (several rows, or a DAY-precision row)
        self._per_day = {s for s in bars if resolver is not None and resolver.dated(s)}
        closed: list[str] = []
        closed_zero_volume: list[str] = []
        shifted_out = 0
        uncovered: dict[str, int] = {}
        for symbol, series in bars.items():
            shifted = shifted_windows_of(series)
            strict = resolver is not None and any(c.strict for c in resolver.candidates(symbol))
            kept = []
            for d in sorted(series):
                if any(lo <= d <= hi for lo, hi in shifted):
                    shifted_out += 1
                elif d not in open_days:
                    closed.append(f"{symbol} {d}")
                    if series[d][4] == 0:
                        closed_zero_volume.append(f"{symbol} {d}")
                elif strict and resolver is not None and not resolver.holder_on(symbol, d):
                    uncovered[symbol] = uncovered.get(symbol, 0) + 1
                else:
                    kept.append(d)
            self._kept[symbol] = kept
        # What the build leaves out, for the gate report and the operator (rows are never dropped silently)
        self.report: dict[str, Any] = dict(report or {}) | {
            "closed_day_bars_dropped": len(closed), "closed_day_zero_volume_bars": closed_zero_volume,
            "shifted_window_bars_dropped": shifted_out,
            "closed_day_examples": closed[:50],
            "uncovered_bars_dropped": sum(uncovered.values()), "uncovered_bars_by_symbol": dict(sorted(uncovered.items()))}
        self._files: dict[str, tuple[str, int]] = {}
        for symbol in sorted(self._kept):
            for year in sorted({d.year for d in self._kept[symbol]}):
                self._files[file_path(symbol, year)] = (symbol, year)

    def __iter__(self):
        return iter(self._files)

    def __len__(self) -> int:
        return len(self._files)

    def __getitem__(self, rel: str) -> list[dict[str, Any]]:
        symbol, year = self._files[rel]
        days = self._kept[symbol]
        first = bisect.bisect_left(days, date(year, 1, 1))
        last = bisect.bisect_left(days, date(year + 1, 1, 1))
        series = self._bars[symbol]
        resolver = self._resolver
        per_day = symbol in self._per_day
        single = resolver.resolve(symbol) if resolver is not None and not per_day else None
        prev: float | None = series[days[first - 1]][3] if first > 0 else None
        rows = []
        for day in days[first:last]:
            o, h, low, c, vol, raw_ref, retrieved_at = series[day]
            instrument = resolver.resolve(symbol, on=day) if per_day else single
            rows.append({
                "timestamp": datetime.combine(day, CLOSE_TIME, tzinfo=NEW_YORK),
                "symbol": symbol, "isin": None, "market": MARKET, "segment": SEGMENT, "interval": INTERVAL,
                "open": o, "high": h, "low": low, "close": c, "adj_close": None, "volume": vol,
                "prev_close": prev, "delivery_qty": None, "delivery_pct": None,
                "source": SOURCE, "trust_level": TRUST_LEVEL, "instrument_id": instrument,
                "raw_ref": raw_ref, "retrieved_at": retrieved_at,
            })
            prev = c
        return rows


def make_curator(resolver: InstrumentResolver | None, *, sessions: SessionsFn = xnys_sessions) -> Curator:
    version = curator_version(BASE_VERSION, resolver) if resolver is not None else BASE_VERSION
    return Curator(
        dataset=EOD_FULL,
        lake=PRICES_LAKE,
        table=PRICES_TABLE,
        schema_version=1,
        version=version,
        columns=PRICE_COLUMNS,
        curate=lambda responses: curate_prices(responses, resolver=resolver, sessions=sessions),
        streaming=True,  # ~8.7 GB of rows at full size: promote checks and writes one file at a time
    )


def curators(resolver: InstrumentResolver | None, *, sessions: SessionsFn = xnys_sessions) -> dict[str, Curator]:
    """The curators this module provides, keyed by dataset (convention shared by the FMP curator modules)."""
    return {EOD_FULL: make_curator(resolver, sessions=sessions)}


def engine_root(build: Mapping[str, Any]) -> str:
    """The directory a ``qe`` config's ``data.lake_root`` should name for a promoted build."""
    return str(build["build_dir"])
