"""Survivorship-free US universe: S&P 500 members on a date (story E15-S3).

Reads two PINNED builds — no "latest" — and nothing else:

    lake/reference/index_membership/dataset=sp500_constituent_history   (E12-S2 curator)
    lake/reference/instruments                                         (schema 2, US extension)

and optionally a build of ``lake/reference/fmp_symbol_changes`` to follow renames, and one of
``lake/reference/fmp_sp500_current`` to check open spells against today's list.

    universe = USUniverse.from_lake(data_root, membership_build="…", instruments_build="…")
    universe.members(date(2010, 6, 30), include_unknown_start=False)   # [Member(symbol_raw, …), …]
    universe.coverage_by_year(range(2000, 2027), include_unknown_start=False)

What a member is:
    * every membership spell covering the date, delisted names included. ``symbol_raw`` is
      always given; ``instrument_id`` is the one the membership curator resolved with the
      SAME instruments build (refused otherwise), or None when it could not say
    * a spell whose start is not in the source (``start_known`` False) has no default: every
      query names ``include_unknown_start``. ``True`` counts it from its earliest possible start
      (the start of the source history: a lookahead/survivorship bias, the name is counted
      before it is proven a member); ``False`` leaves it out until proven, which undercounts
      (2026-12-21 data: about 290 of 500 in 1957, 25 in 2005). Every coverage record says
      which was chosen
    * ``follow_renames=True`` (needs the symbol-changes build): an OPEN spell with no
      ``instrument_id`` is retried along the renames of its raw ticker made after the spell
      began, latest first (FMP's change log keeps a ticker that was renamed later: BK for
      what is now BNY). Closed spells are not retried: their ticker is the one in use when
      they ended. A member found this way says so in ``via_rename``
    * the id a spell names is given for a date only when that instrument row is valid on it.
      A spell is mapped on ONE date (its last day, or the as-of date when open), but FMP's log
      can carry one ticker across holders (FOXA "added 2004", today's Fox Corporation listed
      2019). For a row with DAY-precision dates (identity evidence) outside the date, the
      member gets no ``instrument_id`` and ``withheld_id`` names the one withheld. A row whose
      start is the holder's own rename INTO the ticker (Ball: BLL -> BALL in 2022) is checked
      against its listing date instead, because the company existed before under its old
      ticker. Rows with lake-year or no dates are not checked (not identity evidence)
    * with the current list given, an OPEN spell whose ticker (or the ticker its renames lead
      to) is not on today's list keeps no id: the log missed its removal, and today's holder
      of the raw ticker may be another company (PARA now names Parabolic Technologies)
    * no name is ever compared; nothing is guessed

Coverage (``coverage_by_year``): per year, at 31 December (or the as-of date for the
current year): members, members with an ``instrument_id`` and their share, ISIN-based vs
symbol-based, ids whose row has no dates, unknown starts, renames followed, and the
``include_unknown_start`` choice.

Standard library only, except that ``from_lake`` reads Parquet through pyarrow.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date
import json
from pathlib import Path
from typing import Any

from backtesting.instrument_resolver import InstrumentResolver
from backtesting.providers.fmp import curators_reference as cr

MAX_RENAME_STEPS = 10
RENAMED_IN = "fmp_symbol_changes.new_symbol"  # instrument_us: start bounded by the holder's own rename


def _start_evidence(row: Mapping[str, Any]) -> str | None:
    try:
        return json.loads(row.get("sources") or "{}").get("validity_from")
    except (TypeError, ValueError):
        return None


class UniverseError(ValueError):
    """The pinned builds do not fit together, or one cannot be read."""


def _unknown_start_choice(include_unknown_start: Any) -> bool:
    if not isinstance(include_unknown_start, bool):
        raise UniverseError("include_unknown_start must be True or False: True counts spells whose start the source "
                            "does not give from the start of its history (lookahead/survivorship bias), False leaves "
                            "them out (undercounts)")
    return include_unknown_start


@dataclass(frozen=True)
class Member:
    symbol_raw: str
    instrument_id: str | None
    effective_from: date
    effective_to: date | None
    start_known: bool
    via_rename: str | None = None  # the ticker that resolved, when renames were followed
    withheld_id: str | None = None  # the spell's id, withheld because that row is not valid on the date


@dataclass(frozen=True)
class _Spell:
    symbol: str
    instrument_id: str | None
    effective_from: date
    effective_to: date | None
    start_known: bool

    def covers(self, day: date) -> bool:
        return self.effective_from <= day and (self.effective_to is None or day <= self.effective_to)


class USUniverse:
    def __init__(self, membership_rows: Iterable[Mapping[str, Any]], instrument_rows: Iterable[Mapping[str, Any]],
                 *, membership_build: str, instruments_build: str,
                 symbol_changes: Iterable[Mapping[str, Any]] | None = None, as_of: date | None = None,
                 current: Iterable[str] | None = None):
        rows = list(membership_rows)
        if any(r["index_id"] != cr.INDEX_ID for r in rows):
            raise UniverseError(f"the membership rows are not all {cr.INDEX_ID}")
        self.membership_build, self.instruments_build = membership_build, instruments_build
        self._spells = tuple(_Spell(r["member_symbol_raw"], r["instrument_id"], r["effective_from"],
                                    r["effective_to"], not (r.get("change_reason") or "").startswith(
                                        cr.START_UNKNOWN_PREFIX)) for r in rows)
        instruments = list(instrument_rows)
        self._instruments = {r["instrument_id"]: r for r in instruments}
        self._resolver = InstrumentResolver.from_rows(instruments, build_id=instruments_build)
        stamps = [r["retrieved_at"] for r in rows if r.get("retrieved_at") is not None]
        self.as_of = as_of or (max(stamps).astimezone(UTC).date() if stamps else date.today())
        self._current = None if current is None else frozenset(current)
        self._renames: dict[str, list[tuple[date, str]]] | None = None
        if symbol_changes is not None:
            self._renames = {}
            for c in symbol_changes:
                self._renames.setdefault(c["old_symbol"], []).append((c["change_date"], c["new_symbol"]))

    # ── loading ──────────────────────────────────────────────────────────────
    @classmethod
    def from_lake(cls, data_root: Path, *, membership_build: str, instruments_build: str,
                  symbol_changes_build: str | None = None, current_build: str | None = None,
                  allow_unapproved: bool = False) -> USUniverse:
        """Both builds must be named. The membership build must have been mapped with exactly that
        instruments build (its curator version says which). Preview builds are refused unless
        ``allow_unapproved``."""
        from backtesting import instrument_master as im
        from backtesting import instrument_us as us

        if not membership_build or not instruments_build:
            raise UniverseError("pin both builds: membership_build and instruments_build")
        data_root = Path(data_root)
        try:
            membership, record = us.load_table(data_root, us.REF_TABLES["membership"], membership_build,
                                               allow_unapproved=allow_unapproved)
        except im.InstrumentMasterError as exc:
            raise UniverseError(str(exc)) from exc
        mapped_with = (record.get("curator_version") or "").partition("+instruments=")[2]
        if mapped_with != instruments_build:
            raise UniverseError(f"membership build {membership_build} was mapped with instruments build "
                                f"{mapped_with or 'none'}, not {instruments_build}; pin that one, or curate the "
                                "membership again with this instruments build")
        builds = [b for b in im.list_builds(data_root) if b["build_id"] == instruments_build]
        if not builds:
            raise UniverseError(f"no instruments build {instruments_build!r} under {data_root}")
        if builds[0].get("preview") and not allow_unapproved:
            raise UniverseError(f"instruments build {instruments_build} is a preview of unapproved data")
        instruments = im.read_instruments(Path(builds[0]["build_dir"])).to_pylist()
        changes = None
        if symbol_changes_build is not None:
            try:
                changes, _ = us.load_table(data_root, us.REF_TABLES["symbol_changes"], symbol_changes_build,
                                           allow_unapproved=allow_unapproved)
            except im.InstrumentMasterError as exc:
                raise UniverseError(str(exc)) from exc
        current = None
        if current_build is not None:
            try:
                rows, _ = us.load_table(data_root, us.REF_TABLES["current"], current_build,
                                        allow_unapproved=allow_unapproved)
            except im.InstrumentMasterError as exc:
                raise UniverseError(str(exc)) from exc
            current = [r["fmp_symbol"] for r in rows]
        return cls(membership, instruments, membership_build=membership_build, instruments_build=instruments_build,
                   symbol_changes=changes, current=current)

    # ── members ──────────────────────────────────────────────────────────────
    def _follow(self, spell: _Spell) -> tuple[str | None, str | None]:
        """For an open spell without an id: (instrument_id, ticker) along later renames, or (None, None)."""
        if self._renames is None or spell.effective_to is not None:
            return None, None
        symbol, since = spell.symbol, spell.effective_from
        for _ in range(MAX_RENAME_STEPS):
            later = [(d, new) for d, new in self._renames.get(symbol, ()) if since < d <= self.as_of]
            if not later:
                break
            since, symbol = max(later)
        if symbol == spell.symbol:
            return None, None
        found = self._resolver.resolve(symbol, self.as_of)
        return (found, symbol) if found else (None, None)

    def members(self, on: date, *, include_unknown_start: bool, follow_renames: bool = False) -> list[Member]:
        include_unknown_start = _unknown_start_choice(include_unknown_start)
        if follow_renames and self._renames is None:
            raise UniverseError("follow_renames needs a symbol-changes build")
        out = []
        for spell in self._spells:
            if not spell.covers(on) or (not include_unknown_start and not spell.start_known):
                continue
            instrument, via, withheld = spell.instrument_id, None, None
            if instrument is None and follow_renames:
                instrument, via = self._follow(spell)
            if instrument is not None and not self._valid_on(instrument, on):
                instrument, withheld = None, instrument
            elif instrument is not None and self._stale_open_spell(spell, via):
                instrument, withheld = None, instrument
            out.append(Member(spell.symbol, instrument, spell.effective_from, spell.effective_to, spell.start_known,
                              via, withheld))
        return sorted(out, key=lambda m: (m.symbol_raw, m.effective_from))

    def _stale_open_spell(self, spell: _Spell, via: str | None) -> bool:
        """An open spell whose ticker (or the ticker its renames lead to) is not in today's list: the log
        missed its removal, so today's holder of the raw ticker is not evidence (PARA: now another company)."""
        if self._current is None or spell.effective_to is not None:
            return False
        return (via or spell.symbol) not in self._current

    def _valid_on(self, instrument_id: str, on: date) -> bool:
        """Did this instrument exist on ``on``, as far as its row's dated evidence says?"""
        row = self._instruments.get(instrument_id)
        if row is None or row.get("validity_precision") != "DAY":
            return True
        start, end = row.get("valid_from"), row.get("valid_to")
        if _start_evidence(row) == RENAMED_IN:
            # the holder renamed INTO the ticker on valid_from: it existed before, under its old ticker
            start = row.get("listing_date")
        return (start is None or start <= on) and (end is None or on <= end)

    # ── coverage ─────────────────────────────────────────────────────────────
    def coverage_on(self, day: date, *, include_unknown_start: bool,
                    follow_renames: bool = False) -> dict[str, Any]:
        members = self.members(day, include_unknown_start=include_unknown_start, follow_renames=follow_renames)
        with_id = [m for m in members if m.instrument_id]
        basis = [self._instruments.get(m.instrument_id, {}) for m in with_id]
        return {
            "date": day.isoformat(),
            "members": len(members),
            "with_instrument_id": len(with_id),
            "share_with_instrument_id": round(len(with_id) / len(members), 4) if members else None,
            "isin_basis": sum(1 for r in basis if r.get("id_basis") == "ISIN"),
            "symbol_basis": sum(1 for r in basis if r.get("id_basis") == "SYMBOL"),
            "id_row_without_dates": sum(1 for r in basis if r.get("validity_precision") == "NONE"),
            "without_instrument_id": len(members) - len(with_id),
            "start_unknown": sum(1 for m in members if not m.start_known),
            "via_rename": sum(1 for m in members if m.via_rename),
            "id_withheld_outside_validity": sum(1 for m in members if m.withheld_id),
            "include_unknown_start": include_unknown_start,
        }

    def coverage_by_year(self, years: Sequence[int] | Iterable[int], *, include_unknown_start: bool,
                         follow_renames: bool = False) -> dict[int, dict[str, Any]]:
        out = {}
        for year in years:
            day = min(date(year, 12, 31), self.as_of)
            out[year] = self.coverage_on(day, include_unknown_start=include_unknown_start,
                                         follow_renames=follow_renames)
        return out


def render_coverage(table: Mapping[int, Mapping[str, Any]]) -> list[str]:
    """Markdown table lines for ``coverage_by_year`` output."""
    lines = ["| Year (date) | Members | With id | Share | ISIN-based | Symbol-based | Id row undated | No id | "
             "of which id withheld | Start unknown | Via rename | Unknown starts counted |",
             "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for year, c in table.items():
        share = f"{100 * c['share_with_instrument_id']:.1f}%" if c["share_with_instrument_id"] is not None else "—"
        lines.append(f"| {year} ({c['date']}) | {c['members']} | {c['with_instrument_id']} | {share} | "
                     f"{c['isin_basis']} | {c['symbol_basis']} | {c['id_row_without_dates']} | "
                     f"{c['without_instrument_id']} | {c['id_withheld_outside_validity']} | {c['start_unknown']} | "
                     f"{c['via_rename']} | {'yes' if c['include_unknown_start'] else 'no'} |")
    return lines


def dumps(table: Mapping[int, Mapping[str, Any]]) -> str:
    return json.dumps({str(k): v for k, v in table.items()}, indent=2, sort_keys=True)
