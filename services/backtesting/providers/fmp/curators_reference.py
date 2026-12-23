"""FMP reference curators: delisted companies, symbol changes, S&P 500 membership (story E12-S2).

Four datasets, four tables. Registered by the orchestrator in ``fmp/curators.py`` through
``curators(resolver)``; nothing here grants approval, and ``promote`` still refuses a
dataset the registry has not approved.

    delisted_companies        -> lake/reference/fmp_delisted
    symbol_changes            -> lake/reference/fmp_symbol_changes
    sp500_constituent         -> lake/reference/fmp_sp500_current
    sp500_constituent_history -> lake/reference/index_membership/dataset=sp500_constituent_history

The first three are provider views, like ``fmp_profiles``: what FMP states, in our column
names, nothing inferred. They are evidence that the instrument master reads
(``instrument_us.py``). The fourth is the canonical ``INDEX_MEMBERSHIP`` table (doc 08 §4),
reconstructed from FMP's change log.

Rules shared by all four:
  * column names are ours; FMP's field names appear only in this module
  * an empty value is stored as null, never as ""
  * a record that appears more than once with exactly the same fields is stored once
    (the delisted list repeats rows across pages: 232 repeats in the 2026-12-21 ingest)
  * two DIFFERENT records under one key make the whole build refuse

Delisted companies — key (``fmp_symbol``, ``delisted_date``), not the symbol alone: a ticker
can be delisted, reused by another company, and delisted again. A date that is not
YYYY-MM-DD refuses the build (the gate types ``delistedDate`` as a date). Dates are stored
as FMP gives them, including future dates and 1970-01-01; readers decide what to trust.

Symbol changes — key (``change_date``, ``old_symbol``, ``new_symbol``).

S&P 500 membership — one row per spell of membership of one raw ticker:
  * every change-log row says, on ``date``, which ticker was added and/or removed. A
    ticker is a member from the day it is added; a removal on day R makes R - 1 the last
    day of membership (``effective_to`` is inclusive)
  * events are processed by date, removals before additions on the same date. A removal
    closes the open spell of that ticker
  * an addition while the same ticker already has an open spell, with no removal in
    between, is a log artifact (a relabelled or repeated addition), not a second membership
    (operator decision 2026-12-22). It is merged into the open spell: the start stays the
    earliest addition, and ``change_reason`` starts with ``DUPLICATE_ADD_PREFIX`` naming the
    repeated dates. A CLOSED merged spell (its removal may belong to an earlier company) is
    mapped only when the resolved instrument's own dated evidence covers the spell's START
    (the same instrument resolves strictly on ``effective_from``); otherwise
    ``instrument_id`` stays null and ``summary`` lists it. An OPEN merged spell maps
    normally; ``us_universe.py`` withholds the id on dates the row's evidence does not
    cover (operator decisions 2026-12-22, dates only). Where the log really reused a ticker
    (Chrysler ``C`` from 1957, Citigroup added as ``C`` in 1988, Chrysler removed in 1998),
    the merged spell closes at the removal, stays unmapped (Citigroup is dated from 1977),
    and the later holder has no open spell; the cross-check lists such tickers
  * a removal of a ticker on the same day it was already removed, with nothing open, is the
    matching repeated record and closes nothing (counted in ``duplicate_removals``)
  * ``pairing_ambiguous`` is kept for cases that stay unpairable after that rule; with the
    rules above there are none, so it is always false today
  * a removal with no open spell starts a spell whose start is NOT in the source. The
    table requires ``effective_from``, so it holds the EARLIEST POSSIBLE start: the day
    the same ticker's previous spell ended, else the first date of the source. Such a
    row's ``change_reason`` starts with ``START_UNKNOWN_PREFIX``; readers must treat its
    membership before ``effective_to`` as unproven (``us_universe.py`` does)
  * the current constituent list is NOT used to build spells; it is a cross-check only
    (``cross_check``)
  * ``instrument_id`` comes from the resolver. A closed spell is resolved on its
    ``effective_to``: removal records carry the ticker in use at the time (2026-12-21
    evidence: Chrysler leaves as ``C`` in 1998, Cleveland Electric as ``CVX`` in 1976),
    while additions are often relabelled with a later ticker (Citigroup added as ``C`` in
    1988). An open spell is resolved on the date the log was retrieved. Resolution is
    STRICT: the instrument row's validity must cover that date even when it is the only
    row of the ticker (lake rows are valid from their first lake year, so a spell that
    ended before it is not mapped to today's holder). Null when the resolver cannot say
  * ``announced_date`` is null: FMP gives only the effective date. ``dateAdded`` (text)
    is not used; where it disagrees with ``date`` the ISO ``date`` is kept
  * ``change_reason`` is "added: <reason> | removed: <reason>" from the source's own text

Standard library only at import.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
import re
from typing import Any

from backtesting.instrument_resolver import InstrumentResolver, curator_version
from backtesting.providers.promote import Column, Curator
from backtesting.providers.registry import PromotionRefused
from backtesting.providers.validate import LandedResponse
from backtesting.reference_tables import INDEX_MEMBERSHIP, ReferenceTableError, validate_rows

PROVIDER = "fmp"
LAKE = "lake"
DATA_FILE = "part-0.parquet"

DELISTED = "delisted_companies"
SYMBOL_CHANGES = "symbol_changes"
SP500_CURRENT = "sp500_constituent"
SP500_HISTORY = "sp500_constituent_history"

DELISTED_TABLE = "reference/fmp_delisted"
SYMBOL_CHANGES_TABLE = "reference/fmp_symbol_changes"
SP500_CURRENT_TABLE = "reference/fmp_sp500_current"
MEMBERSHIP_TABLE = f"{INDEX_MEMBERSHIP.table}/dataset={SP500_HISTORY}"
INDEX_ID = "SP500"

START_UNKNOWN_PREFIX = "added: not in the source"
DUPLICATE_ADD_PREFIX = "DUPLICATE_ADD:"
_START_UNKNOWN = f"{START_UNKNOWN_PREFIX} (start unknown; effective_from is the earliest possible date)"
_NO_REASON = "no reason given"
_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

DELISTED_COLUMNS: tuple[Column, ...] = (
    Column("fmp_symbol", "string", nullable=False),
    Column("company_name", "string"),
    Column("exchange", "string"),
    Column("ipo_date", "date"),  # FMP's claim; null when it is not YYYY-MM-DD
    Column("delisted_date", "date", nullable=False),
)
SYMBOL_CHANGE_COLUMNS: tuple[Column, ...] = (
    Column("change_date", "date", nullable=False),
    Column("old_symbol", "string", nullable=False),
    Column("new_symbol", "string", nullable=False),
    Column("company_name", "string"),
)
SP500_CURRENT_COLUMNS: tuple[Column, ...] = (
    Column("fmp_symbol", "string", nullable=False),
    Column("company_name", "string"),
    Column("date_first_added", "date"),
    Column("cik", "string"),
)


# ── small parsers ─────────────────────────────────────────────────────────────
def _text(value: Any) -> str | None:
    if value is None:
        return None
    text = value if isinstance(value, str) else str(value)
    text = text.strip()
    return text or None


def _iso_date(value: Any) -> date | None:
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    if not isinstance(value, str) or not _ISO_DATE_RE.match(value.strip()):
        return None
    try:
        return date.fromisoformat(value.strip())
    except ValueError:
        return None


def _required_date(value: Any, where: str, name: str) -> date:
    parsed = _iso_date(value)
    if parsed is None:
        raise PromotionRefused(f"{where}: {name}={value!r} is not a date (YYYY-MM-DD). Nothing was written.")
    return parsed


def _dedupe(rows: Iterable[tuple[dict[str, Any], LandedResponse, int]], key: Sequence[str], what: str
            ) -> list[dict[str, Any]]:
    """Keep the first of exactly-equal records; refuse two different records under one key."""
    seen: dict[tuple[Any, ...], tuple[dict[str, Any], str]] = {}
    out = []
    for row, resp, number in rows:
        k = tuple(row[name] for name in key)
        payload = {n: v for n, v in row.items() if n not in ("raw_ref", "retrieved_at")}
        if k in seen:
            first, where = seen[k]
            if first != payload:
                shown = ", ".join(f"{n}={v!s}" for n, v in zip(key, k, strict=True))
                raise PromotionRefused(f"{what}: two different records for ({shown}): {where} and "
                                       f"{resp.raw_ref} record {number}. Nothing was written.")
            continue
        seen[k] = (payload, f"{resp.raw_ref} record {number}")
        out.append(row)
    return out


def _records(responses: Iterable[LandedResponse]) -> Iterable[tuple[Mapping[str, Any], LandedResponse, int]]:
    for resp in responses:
        for number, record in enumerate(resp.records):
            yield record, resp, number


# ── delisted companies ────────────────────────────────────────────────────────
def delisted_row(record: Mapping[str, Any], resp: LandedResponse, number: int) -> dict[str, Any]:
    where = f"{resp.raw_ref} record {number}"
    symbol = _text(record.get("symbol"))
    if symbol is None:
        raise PromotionRefused(f"{where}: a delisted record has no symbol. Nothing was written.")
    return {
        "fmp_symbol": symbol,
        "company_name": _text(record.get("companyName")),
        "exchange": _text(record.get("exchange")),
        "ipo_date": _iso_date(record.get("ipoDate")),
        "delisted_date": _required_date(record.get("delistedDate"), where, "delistedDate"),
        "raw_ref": resp.raw_ref,
        "retrieved_at": resp.retrieved_at,
    }


def curate_delisted(responses: Iterable[LandedResponse]) -> dict[str, list[dict[str, Any]]]:
    rows = _dedupe(((delisted_row(r, resp, n), resp, n) for r, resp, n in _records(responses)),
                   ("fmp_symbol", "delisted_date"), DELISTED)
    rows.sort(key=lambda r: (r["fmp_symbol"], r["delisted_date"]))
    return {DATA_FILE: rows}


# ── symbol changes ────────────────────────────────────────────────────────────
def symbol_change_row(record: Mapping[str, Any], resp: LandedResponse, number: int) -> dict[str, Any]:
    where = f"{resp.raw_ref} record {number}"
    old, new = _text(record.get("oldSymbol")), _text(record.get("newSymbol"))
    if old is None or new is None:
        raise PromotionRefused(f"{where}: a symbol change needs oldSymbol and newSymbol. Nothing was written.")
    return {
        "change_date": _required_date(record.get("date"), where, "date"),
        "old_symbol": old,
        "new_symbol": new,
        "company_name": _text(record.get("companyName")),
        "raw_ref": resp.raw_ref,
        "retrieved_at": resp.retrieved_at,
    }


def curate_symbol_changes(responses: Iterable[LandedResponse]) -> dict[str, list[dict[str, Any]]]:
    rows = _dedupe(((symbol_change_row(r, resp, n), resp, n) for r, resp, n in _records(responses)),
                   ("change_date", "old_symbol", "new_symbol"), SYMBOL_CHANGES)
    rows.sort(key=lambda r: (r["change_date"], r["old_symbol"], r["new_symbol"]))
    return {DATA_FILE: rows}


# ── current S&P 500 list ──────────────────────────────────────────────────────
def curate_sp500_current(responses: Iterable[LandedResponse]) -> dict[str, list[dict[str, Any]]]:
    def row(record: Mapping[str, Any], resp: LandedResponse, number: int) -> dict[str, Any]:
        symbol = _text(record.get("symbol"))
        if symbol is None:
            raise PromotionRefused(f"{resp.raw_ref} record {number}: a constituent has no symbol. "
                                   "Nothing was written.")
        return {"fmp_symbol": symbol, "company_name": _text(record.get("name")),
                "date_first_added": _iso_date(record.get("dateFirstAdded")), "cik": _text(record.get("cik")),
                "raw_ref": resp.raw_ref, "retrieved_at": resp.retrieved_at}

    rows = _dedupe(((row(r, resp, n), resp, n) for r, resp, n in _records(responses)), ("fmp_symbol",),
                   SP500_CURRENT)
    rows.sort(key=lambda r: r["fmp_symbol"])
    return {DATA_FILE: rows}


# ── S&P 500 membership: spells from the change log ────────────────────────────
@dataclass(frozen=True)
class Event:
    """One side of one change-log row: a ticker added or removed on ``day``."""

    day: date
    kind: str  # "add" | "remove"
    symbol: str
    reason: str | None
    raw_ref: str
    retrieved_at: datetime
    date_text_disagrees: bool = False


@dataclass
class Spell:
    symbol: str
    effective_from: date  # earliest possible when ``start_known`` is False
    start_known: bool
    removal_day: date | None = None  # first day NOT a member; None = still a member
    add_event: Event | None = None
    remove_event: Event | None = None
    duplicate_adds: list[Event] = field(default_factory=list)  # repeated additions merged into this spell
    pairing_ambiguous: bool = False

    @property
    def effective_to(self) -> date | None:
        return None if self.removal_day is None else self.removal_day - timedelta(days=1)


@dataclass
class Reconstruction:
    spells: list[Spell]
    source_start: date | None
    events: int
    rows: int
    removals_without_open_spell: int = 0
    additions_while_open: list[str] = field(default_factory=list)
    duplicate_removals: list[str] = field(default_factory=list)
    date_text_disagreements: list[str] = field(default_factory=list)


def history_events(responses: Iterable[LandedResponse]) -> tuple[list[Event], int, list[str]]:
    """The add/remove events of the change log, in FMP's row order. Also the row count and the
    rows whose text date (``dateAdded``) names another day than ``date``."""
    events: list[Event] = []
    disagree: list[str] = []
    rows = 0
    for record, resp, number in _records(responses):
        rows += 1
        where = f"{resp.raw_ref} record {number}"
        day = _required_date(record.get("date"), where, "date")
        text = _text(record.get("dateAdded"))
        if text:
            try:
                if datetime.strptime(text, "%B %d, %Y").date() != day:
                    disagree.append(f"{day.isoformat()}: dateAdded {text!r}")
            except ValueError:
                disagree.append(f"{day.isoformat()}: dateAdded {text!r} is not a date")
        reason = _text(record.get("reason"))
        added, removed = _text(record.get("addedTicker")), _text(record.get("removedTicker"))
        if added is None and removed is None:
            raise PromotionRefused(f"{where}: a change names neither an added nor a removed ticker. "
                                   "Nothing was written.")
        if added is not None:
            events.append(Event(day, "add", added, reason, resp.raw_ref, resp.retrieved_at))
        if removed is not None:
            events.append(Event(day, "remove", removed, reason, resp.raw_ref, resp.retrieved_at))
    return events, rows, sorted(disagree)


def reconstruct(events: Sequence[Event], *, rows: int = 0) -> Reconstruction:
    """Spells of membership from add/remove events (rules in the module docstring)."""
    ordered = sorted(events, key=lambda e: (e.day, 0 if e.kind == "remove" else 1, e.symbol))
    source_start = ordered[0].day if ordered else None
    result = Reconstruction(spells=[], source_start=source_start, events=len(ordered), rows=rows)
    open_by_symbol: dict[str, list[Spell]] = {}
    last_removal: dict[str, date] = {}
    for event in ordered:
        opened = open_by_symbol.setdefault(event.symbol, [])
        if event.kind == "remove":
            if opened:
                spell = opened.pop()
            elif last_removal.get(event.symbol) == event.day:
                # removed again on the day it was removed (the merge above leaves nothing open): a repeated
                # removal record, the counterpart of a duplicate addition. It closes nothing.
                result.duplicate_removals.append(f"{event.symbol} removed again on {event.day.isoformat()}")
                continue
            else:
                assert source_start is not None
                spell = Spell(event.symbol, last_removal.get(event.symbol, source_start), start_known=False)
                result.spells.append(spell)
                result.removals_without_open_spell += 1
            spell.removal_day, spell.remove_event = event.day, event
            last_removal[event.symbol] = event.day
        elif opened:  # added again while open: a log artifact, merged into the open spell
            spell = opened[-1]
            spell.duplicate_adds.append(event)
            result.additions_while_open.append(f"{event.symbol} added {event.day.isoformat()} while open since "
                                               f"{spell.effective_from.isoformat()}; merged")
        else:
            spell = Spell(event.symbol, event.day, start_known=True, add_event=event)
            opened.append(spell)
            result.spells.append(spell)
    result.spells.sort(key=lambda s: (s.symbol, s.effective_from, s.removal_day or date.max))
    return result


def change_reason(spell: Spell) -> str:
    added = (f"added: {spell.add_event.reason or _NO_REASON}" if spell.start_known and spell.add_event
             else _START_UNKNOWN)
    if spell.duplicate_adds:
        again = ", ".join(e.day.isoformat() for e in spell.duplicate_adds)
        added = f"{DUPLICATE_ADD_PREFIX} added again on {again} while open, merged | {added}"
    if spell.remove_event is None:
        return added
    return f"{added} | removed: {spell.remove_event.reason or _NO_REASON}"


def resolution_date(spell: Spell, as_of: date) -> date:
    """The date a spell's raw ticker is resolved on: its last day, or ``as_of`` when still open."""
    return spell.effective_to if spell.effective_to is not None else as_of


def start_covered(spell: Spell, instrument: str, resolver: InstrumentResolver) -> bool:
    """A CLOSED merged spell (DUPLICATE_ADD) is mapped only if the instrument's own dated evidence reaches back to
    the spell's start: the same instrument, resolved strictly on ``effective_from``. Dates only, no names."""
    return resolver.resolve(spell.symbol, spell.effective_from, strict=True) == instrument


def membership_rows(recon: Reconstruction, resolver: InstrumentResolver | None) -> list[dict[str, Any]]:
    rows = []
    for spell in recon.spells:
        source = spell.remove_event or spell.add_event
        assert source is not None
        as_of = max(e.retrieved_at for e in (spell.add_event, spell.remove_event) if e is not None).date()
        instrument = None
        if resolver is not None and not spell.pairing_ambiguous:
            instrument = resolver.resolve(spell.symbol, resolution_date(spell, as_of), strict=True)
            if (instrument is not None and spell.duplicate_adds and spell.removal_day is not None
                    and not start_covered(spell, instrument, resolver)):
                instrument = None
        rows.append({
            "index_id": INDEX_ID,
            "instrument_id": instrument,
            "member_symbol_raw": spell.symbol,
            "effective_from": spell.effective_from,
            "effective_to": spell.effective_to,
            "announced_date": None,
            "change_reason": change_reason(spell),
            "raw_ref": source.raw_ref,
            "retrieved_at": source.retrieved_at,
        })
    return rows


def validate_membership(rows: Sequence[Mapping[str, Any]], *, where: str = DATA_FILE) -> None:
    """``INDEX_MEMBERSHIP`` rules, with the provenance ``promote`` will stamp."""
    stamped = {"provider": PROVIDER, "provider_dataset": SP500_HISTORY,
               "schema_version": INDEX_MEMBERSHIP.schema_version}
    try:
        validate_rows(INDEX_MEMBERSHIP, [r | stamped for r in rows], where=where)
    except ReferenceTableError as exc:
        raise PromotionRefused(f"{exc}. Nothing was written.") from exc


def curate_membership(responses: Iterable[LandedResponse], resolver: InstrumentResolver | None
                      ) -> dict[str, list[dict[str, Any]]]:
    events, count, disagree = history_events(responses)
    recon = reconstruct(events, rows=count)
    recon.date_text_disagreements = disagree
    rows = membership_rows(recon, resolver)
    validate_membership(rows)
    return {DATA_FILE: rows}


# ── cross-check and report figures ────────────────────────────────────────────
def members_on(spells: Iterable[Spell], day: date, *, include_unknown_start: bool = True) -> set[str]:
    return {s.symbol for s in spells
            if s.effective_from <= day and (s.effective_to is None or day <= s.effective_to)
            and (include_unknown_start or s.start_known)}


def cross_check(recon: Reconstruction, current: Iterable[str]) -> dict[str, Any]:
    """Does the reconstruction reproduce the current constituent list? (cross-check only)"""
    current = set(current)
    still = {s.symbol for s in recon.spells if s.removal_day is None}
    return {
        "current_list": len(current),
        "open_in_reconstruction": len(still),
        "open_spells": sum(1 for s in recon.spells if s.removal_day is None),
        "in_both": len(current & still),
        "current_but_not_open": sorted(current - still),
        "open_but_not_current": sorted(still - current),
    }


def summary(recon: Reconstruction, rows: Sequence[Mapping[str, Any]] | None = None) -> dict[str, Any]:
    spells = recon.spells
    out: dict[str, Any] = {
        "change_log_rows": recon.rows,
        "events": recon.events,
        "source_start": recon.source_start.isoformat() if recon.source_start else None,
        "spells": len(spells),
        "spells_closed": sum(1 for s in spells if s.removal_day is not None),
        "spells_open": sum(1 for s in spells if s.removal_day is None),
        "spells_start_unknown": sum(1 for s in spells if not s.start_known),
        "spells_pairing_ambiguous": sum(1 for s in spells if s.pairing_ambiguous),
        "spells_with_duplicate_adds": sum(1 for s in spells if s.duplicate_adds),
        "tickers": len({s.symbol for s in spells}),
        "tickers_with_several_spells": sum(1 for sym in {s.symbol for s in spells}
                                           if sum(1 for s in spells if s.symbol == sym) > 1),
        "additions_while_open": list(recon.additions_while_open),
        "duplicate_removals": list(recon.duplicate_removals),
        "date_text_disagreements": list(recon.date_text_disagreements),
    }
    if rows is not None:
        out["spells_with_instrument_id"] = sum(1 for r in rows if r["instrument_id"])
        out["spells_without_instrument_id"] = sum(1 for r in rows if not r["instrument_id"])
        out["duplicate_add_spells_unmapped"] = sorted(
            f"{r['member_symbol_raw']} {r['effective_from']}..{r['effective_to'] or 'open'}" for r in rows
            if not r["instrument_id"] and (r.get("change_reason") or "").startswith(DUPLICATE_ADD_PREFIX))
    return out


# ── registration ──────────────────────────────────────────────────────────────
DELISTED_CURATOR = Curator(dataset=DELISTED, lake=LAKE, table=DELISTED_TABLE, schema_version=1, version="1",
                           columns=DELISTED_COLUMNS, curate=curate_delisted)
SYMBOL_CHANGES_CURATOR = Curator(dataset=SYMBOL_CHANGES, lake=LAKE, table=SYMBOL_CHANGES_TABLE, schema_version=1,
                                 version="1", columns=SYMBOL_CHANGE_COLUMNS, curate=curate_symbol_changes)
SP500_CURRENT_CURATOR = Curator(dataset=SP500_CURRENT, lake=LAKE, table=SP500_CURRENT_TABLE, schema_version=1,
                                version="1", columns=SP500_CURRENT_COLUMNS, curate=curate_sp500_current)


def membership_curator(resolver: InstrumentResolver) -> Curator:
    return Curator(dataset=SP500_HISTORY, lake=INDEX_MEMBERSHIP.lake, table=MEMBERSHIP_TABLE,
                   schema_version=INDEX_MEMBERSHIP.schema_version, version=curator_version("4", resolver),
                   columns=INDEX_MEMBERSHIP.columns,
                   curate=lambda responses: curate_membership(responses, resolver))


def curators(resolver: InstrumentResolver) -> dict[str, Curator]:
    """The four reference curators. Only the membership curator maps instruments."""
    return {
        DELISTED: DELISTED_CURATOR,
        SYMBOL_CHANGES: SYMBOL_CHANGES_CURATOR,
        SP500_CURRENT: SP500_CURRENT_CURATOR,
        SP500_HISTORY: membership_curator(resolver),
    }
