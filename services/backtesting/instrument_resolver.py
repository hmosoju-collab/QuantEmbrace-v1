"""Provider symbol -> our ``instrument_id``, as of a date (shared contract for the FMP curators).

Every curated table keyed on ``instrument_id`` (corporate actions, earnings events,
fundamentals, index membership, US prices) maps a provider's symbol through ONE resolver
built from ONE instrument-master build. The build id is part of each curator's version
(``curator_version``), so a curated build always says which identity table it was mapped
with, and a new instrument build gives a new curated build id instead of silently reusing
an old one.

Contract (stable; curators and loaders code against it):

    resolver = InstrumentResolver.from_lake(data_root)          # latest intact build
    resolver = InstrumentResolver.from_rows(rows, build_id="t")  # tests
    resolver.build_id                                            # instrument build used
    resolver.resolve("AAPL", on=date(2020, 1, 2))                # "US0378331005@NASDAQ" | None
    resolver.resolve("RELIANCE.BO", key="fmp_bse")               # BSE cross-listing
    resolver.resolve("T", on=date(1990, 1, 2), strict=True)      # every row's dates enforced
    curator_version("1", resolver)                               # "1+resolver=2+instruments=<build>"

Rules:
    * ``None`` means "cannot say which instrument". It is never a guess: a symbol with two
      candidates and no date (or a date that both or neither cover) is ``None``.
    * Validity is the instrument row's ``valid_from``/``valid_to`` (inclusive; empty = unbounded).
    * A row with ``validity_precision = YEAR`` (lake coverage from directory names) or ``NONE``
      (no dated evidence) is LENIENT: with exactly ONE candidate the date is not used to reject
      it, because provider history (dividends since 1970, statements since 1985) legitimately
      predates our first bar.
    * A row with ``validity_precision = DAY`` is STRICT: its dates come from identity evidence
      (an FMP delisting date, an IPO date, a symbol change; ``instrument_us.py``), so a date
      outside them is rejected even when it is the only candidate. This is how ticker reuse
      is handled: the master gives each holder of a reused ticker its own row with dates.
    * RENAMED-IN rows (DAY row whose ``sources.validity_from`` is ``fmp_symbol_changes.new_symbol``:
      the holder's own rename INTO the ticker set ``valid_from``, e.g. Ball Corp BLL -> BALL on
      2022-05-10). The ticker dates from the rename, but the COMPANY existed before under its
      old ticker, and FMP serves a company's whole history under its current ticker. So the
      default (provider-keyed) lookup treats such a row as valid from its ``listing_date``
      (when known and earlier); without a listing date the rename date stays. ``valid_to`` is
      unchanged. Only these rows are widened: a row whose start is a rename OUT of the ticker
      (``fmp_symbol_changes.old_symbol``: a DIFFERENT company held it before) or an IPO date
      keeps its dates, and if a widened row overlaps another holder's row of the same ticker,
      a date both cover is ``None``, never one of them. ``strict=True`` ("who traded under
      this ticker on that date", index membership) keeps the ticker dates.
    * The resolver reads; it never writes and never fetches.

Standard library only at import; ``from_lake`` imports pyarrow through the master's reader.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date
import json
from pathlib import Path
from types import MappingProxyType
from typing import Any

STRICT_PRECISION = "DAY"  # validity from dated identity evidence; enforced even for a single candidate
RENAMED_IN = "fmp_symbol_changes.new_symbol"  # instrument_us: start is the holder's own rename INTO the ticker


@dataclass(frozen=True)
class Candidate:
    instrument_id: str
    valid_from: date | None
    valid_to: date | None  # inclusive; None = still valid
    strict: bool = False  # True for DAY-precision validity: the date is always enforced
    listed_from: date | None = None  # renamed-in rows only: the company's listing date, before valid_from

    def covers(self, on: date) -> bool:
        """Ticker validity: did this row's holder trade under the ticker on ``on``?"""
        return (self.valid_from is None or self.valid_from <= on) and (self.valid_to is None or on <= self.valid_to)

    def holds(self, on: date) -> bool:
        """Company validity: is a provider record of the ticker dated ``on`` this row's company?
        The same as ``covers`` except for a renamed-in row, which reaches back to its listing date."""
        start = self.listed_from if self.listed_from is not None else self.valid_from
        return (start is None or start <= on) and (self.valid_to is None or on <= self.valid_to)


@dataclass(frozen=True)
class InstrumentResolver:
    build_id: str
    _index: Mapping[tuple[str, str], tuple[Candidate, ...]] = field(repr=False)

    @classmethod
    def from_rows(cls, rows: Iterable[Mapping[str, Any]], *, build_id: str) -> InstrumentResolver:
        """``rows``: instrument-master rows (``instrument_id``, ``provider_symbols`` as a JSON object
        or dict, ``valid_from``, ``valid_to``, optionally ``validity_precision``, and for the
        renamed-in rule ``sources`` (JSON object or dict) and ``listing_date``)."""
        index: dict[tuple[str, str], list[Candidate]] = {}
        for row in rows:
            symbols = row.get("provider_symbols") or {}
            if isinstance(symbols, str):
                symbols = json.loads(symbols) if symbols.strip() else {}
            strict = row.get("validity_precision") == STRICT_PRECISION
            valid_from = _as_date(row.get("valid_from"))
            listed_from = None
            if strict and valid_from is not None and _start_evidence(row) == RENAMED_IN:
                listing = _as_date(row.get("listing_date"))
                if listing is not None and listing < valid_from:
                    listed_from = listing
            cand = Candidate(row["instrument_id"], valid_from, _as_date(row.get("valid_to")), strict=strict,
                             listed_from=listed_from)
            for key, value in symbols.items():
                if value:
                    index.setdefault((str(key), str(value)), []).append(cand)
        return cls(build_id, MappingProxyType({k: tuple(v) for k, v in index.items()}))

    @classmethod
    def from_lake(cls, data_root: Path, build_id: str | None = None) -> InstrumentResolver:
        """The given build, or else the newest one (by ``created_utc``), of the instrument master
        under ``data_root``. ``read_instruments`` refuses a build that no longer matches its record."""
        from backtesting import instrument_master as im

        builds = im.list_builds(Path(data_root))
        if build_id is not None:
            builds = [b for b in builds if b["build_id"] == build_id]
        if not builds:
            raise im.InstrumentMasterError(f"no instrument-master build {build_id or ''} under {data_root}".strip())
        chosen = builds[-1]
        table = im.read_instruments(Path(chosen["build_dir"]))
        return cls.from_rows(table.to_pylist(), build_id=chosen["build_id"])

    def candidates(self, symbol: str, *, key: str = "fmp") -> tuple[Candidate, ...]:
        return self._index.get((key, symbol), ())

    def resolve(self, symbol: str, on: date | None = None, *, key: str = "fmp", strict: bool = False) -> str | None:
        """``strict=True`` enforces every candidate's dates, lenient rows included (and then
        needs ``on``). Use it when the question is "who traded under this ticker on that
        date" (index membership), not "which company is this provider symbol now"."""
        cands = self.candidates(symbol, key=key)
        if strict:
            if on is None:
                return None
            covering = [c for c in cands if c.covers(on)]
            return covering[0].instrument_id if len(covering) == 1 else None
        if len(cands) == 1:
            only = cands[0]
            return None if only.strict and on is not None and not only.holds(on) else only.instrument_id
        if not cands or on is None:
            return None
        covering = [c for c in cands if c.holds(on)]
        return covering[0].instrument_id if len(covering) == 1 else None

    def dated(self, symbol: str, *, key: str = "fmp") -> bool:
        """Does the (non-strict) answer for ``symbol`` depend on the date? True when it has
        more than one candidate or a strict one; then resolve per record date."""
        cands = self.candidates(symbol, key=key)
        return len(cands) > 1 or any(c.strict for c in cands)

    def holder_on(self, symbol: str, on: date, *, key: str = "fmp") -> bool:
        """Does at least one candidate hold ``symbol`` on ``on`` (company validity)? False means
        no row of the identity table says whose a record of that date is."""
        return any(c.holds(on) for c in self.candidates(symbol, key=key))


# The resolver's matching rules. Bump when the same instrument build would map a symbol differently, so
# every resolver-bound curator's version (and so its build ids) changes with it.
#   1: first rules (2026-12-22)
#   2: renamed-into tickers resolve from the company's listing date (review finding #4, 2026-12-22)
RESOLVER_RULES = "2"


def curator_version(base: str, resolver: InstrumentResolver) -> str:
    """A curator version that names the resolver rules and the identity table its rows were mapped with.
    ``+instruments=<build>`` stays last (before any curator suffix) so readers can take the build after it."""
    return f"{base}+resolver={RESOLVER_RULES}+instruments={resolver.build_id}"


def _start_evidence(row: Mapping[str, Any]) -> str | None:
    sources = row.get("sources")
    if isinstance(sources, str):
        try:
            sources = json.loads(sources) if sources.strip() else {}
        except ValueError:
            return None
    return sources.get("validity_from") if isinstance(sources, Mapping) else None


def _as_date(value: Any) -> date | None:
    if value is None or isinstance(value, date):
        return value
    text = str(value).strip()
    return date.fromisoformat(text[:10]) if text else None
