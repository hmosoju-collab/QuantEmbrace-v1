"""Point-in-time rules for fundamentals: ``available_at`` and revision identity (stories E15-S1, E15-S2).

The rules are docs/fmp/11 §4 and §5, made exact here. Everything in this module is a pure
function of its arguments; nothing reads the lake, the network or the clock.

``available_at`` (E15-S1)
-------------------------
A row may be used from ``available_at``. It is always the OPEN of an exchange session, as a
timezone-aware UTC timestamp:

    US   09:30 America/New_York      NSE   09:15 Asia/Kolkata

and always the open of the first session STRICTLY AFTER a base date. The base date and the
quality label are chosen by the first rule that applies:

    FILED       base = filing_date. Only when filing_date > period_end, the market allows FILED
                (US: yes; NSE: never, docs/fmp/05 §5) and the filing date is not later than
                the date we retrieved the row (a filing date in our future is not a real one).
                ``accepted_at`` is stored but not used: its time zone is not stated by FMP. In
                the probe, acceptance after the US close carries the NEXT day as filing date
                (META FY2025: accepted 2026-01-28 19:13, filed 2026-01-29), so "next session
                after the filing date" is never earlier than the real publication.
    ANNOUNCED   base = the results-announcement date (NSE, story E11-S4). Only when it is
                later than period_end and not later than the retrieval date.
    FIRST_SEEN  base = the exchange-local date of ``first_seen_at`` (our own clock), when it
                is later than period_end and within FIRST_SEEN_WINDOW_DAYS of it — a period
                captured by our ingestion soon after it was reported.
    ESTIMATED   base = period_end + ESTIMATED_LAG_DAYS[(market, freq)]. Not backtest-eligible
                by default (loaders refuse it without an explicit opt-in).
    NONE        no period_end: no ``available_at``.

Every rule's base date is on or after period_end and ``available_at`` is the open of a
session strictly after it, so ``available_at`` is never on or before period_end
(``available_after_period_end_problem`` is the check a writer or validator runs).

Sessions: ``WeekdaySessions`` treats every Monday-Friday as a session. Its answer can be a
holiday, which is EARLIER than the true next session, but no session lies between the two,
so no decision taken on a real session can see a row sooner than it would with an exact
calendar. A Saturday special session is skipped, which is later (safe). ``CalendarSessions``
wraps the repository's NSE session calendar (``governance/calendars/nse-session-v1.json``)
and uses the weekday rule only for dates the calendar has not CONFIRMED. There is no US
holiday calendar in the repository; US uses the weekday rule.

Revisions (E15-S2)
------------------
``values_hash`` is the SHA-256 of a canonical encoding of a row's numbers: the core line
items and every number inside ``extra``, plus ``reported_currency``. A curated build is ONE
observation of FMP's view; ``number_revisions`` turns several observations of one period
(ordered by when we saw them) into revisions 0, 1, …, dropping an observation whose hash
equals the one just before it. A revision after the first is usable only from the first
session after it was first seen (``revision_floor``).

Standard library only.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
import hashlib
import json
import math
from pathlib import Path
from typing import Any, Protocol
from zoneinfo import ZoneInfo

# ── qualities (doc 11 §4) ────────────────────────────────────────────────────
FILED, ANNOUNCED, FIRST_SEEN, ESTIMATED, NONE = "FILED", "ANNOUNCED", "FIRST_SEEN", "ESTIMATED", "NONE"
QUALITIES = (FILED, ANNOUNCED, FIRST_SEEN, ESTIMATED, NONE)
ELIGIBLE_BY_DEFAULT = (FILED, ANNOUNCED, FIRST_SEEN)  # loaders refuse the rest without an opt-in

# ── markets ──────────────────────────────────────────────────────────────────
US, NSE = "US", "NSE"
SESSION_OPEN: Mapping[str, tuple[time, ZoneInfo]] = {
    US: (time(9, 30), ZoneInfo("America/New_York")),
    NSE: (time(9, 15), ZoneInfo("Asia/Kolkata")),
}
FILED_ALLOWED = {US: True, NSE: False}  # Indian FMP filing dates equal the period end (doc 05 §5)

ANNUAL, QUARTER = "annual", "quarter"
# Conservative fixed lags for rows with no publication date (doc 11 §4 proposal, set here).
# US: 10-K due 60-90 days after year end, 10-Q 40-45 days. India (SEBI LODR reg. 33): quarterly
# results within 45 days, annual (and Q4) audited results within 60 days. 60 / 90 covers both.
ESTIMATED_LAG_DAYS: Mapping[tuple[str, str], int] = {
    (US, QUARTER): 60, (US, ANNUAL): 90, (NSE, QUARTER): 60, (NSE, ANNUAL): 90,
}
# How soon after period end our first sight of a period still counts as "captured going forward".
# Twice the estimated lag: a quarter first seen within 120 days, a year within 180 days.
FIRST_SEEN_WINDOW_DAYS: Mapping[tuple[str, str], int] = {
    key: 2 * lag for key, lag in ESTIMATED_LAG_DAYS.items()
}


class PitError(ValueError):
    """An argument the rules cannot place in time (unknown market or frequency, naive timestamp)."""


def _market(market: str) -> str:
    if market not in SESSION_OPEN:
        raise PitError(f"no session rule for market {market!r} (known: {sorted(SESSION_OPEN)})")
    return market


def _freq(freq: str) -> str:
    if freq not in (ANNUAL, QUARTER):
        raise PitError(f"frequency {freq!r} is not {ANNUAL!r} or {QUARTER!r}")
    return freq


def freq_of_period(fiscal_period: str) -> str:
    """``annual`` for FY, ``quarter`` for Q1-Q4 (FMP's labels)."""
    label = (fiscal_period or "").strip().upper()
    if label == "FY":
        return ANNUAL
    if label in ("Q1", "Q2", "Q3", "Q4"):
        return QUARTER
    raise PitError(f"fiscal period {fiscal_period!r} is neither FY nor Q1-Q4")


# ── sessions ─────────────────────────────────────────────────────────────────
class Sessions(Protocol):
    name: str

    def next_after(self, day: date) -> date:
        """The first session strictly after ``day``."""
        ...


@dataclass(frozen=True)
class WeekdaySessions:
    """Every Monday-Friday is a session. See the module docstring for why this is safe."""

    name: str = "weekday"

    def next_after(self, day: date) -> date:
        nxt = day + timedelta(days=1)
        while nxt.weekday() >= 5:
            nxt += timedelta(days=1)
        return nxt


@dataclass(frozen=True)
class CalendarSessions:
    """A versioned session calendar (``qe.data.session_calendar.SessionCalendar`` or anything with
    ``session_info(d)`` returning ``status`` and ``is_session``). Dates it has not CONFIRMED fall
    back to the weekday rule, one date at a time."""

    calendar: Any
    name: str = "calendar"

    def next_after(self, day: date) -> date:
        nxt = day + timedelta(days=1)
        for _ in range(60):  # no market is closed for two months
            info = self.calendar.session_info(nxt)
            if info.status == "CONFIRMED":
                if info.is_session:
                    return nxt
            elif nxt.weekday() < 5:
                return nxt
            nxt += timedelta(days=1)
        raise PitError(f"no session within 60 days after {day} in calendar {self.name}")


def nse_calendar_sessions(repo_root: Path, version: str = "v1") -> CalendarSessions:
    """The repository's NSE calendar as ``Sessions``. Imports ``qe`` only here."""
    from qe.data.session_calendar import load_calendar

    cal = load_calendar(version, repo_root)
    return CalendarSessions(cal, name=f"nse-session-{version}:{cal.digest[:12]}")


def session_open(market: str, day: date) -> datetime:
    """The open of the session on ``day`` (exchange local time) as a UTC timestamp."""
    clock, tz = SESSION_OPEN[_market(market)]
    return datetime.combine(day, clock, tzinfo=tz).astimezone(UTC)


def local_date(market: str, moment: datetime) -> date:
    """The exchange-local date of a timezone-aware moment."""
    if moment.tzinfo is None:
        raise PitError(f"{moment!r} has no time zone")
    return moment.astimezone(SESSION_OPEN[_market(market)][1]).date()


def open_after(market: str, day: date, sessions: Sessions) -> datetime:
    """Open of the first session strictly after ``day``."""
    return session_open(market, sessions.next_after(day))


# ── available_at (E15-S1) ────────────────────────────────────────────────────
@dataclass(frozen=True)
class Availability:
    available_at: datetime | None
    quality: str
    basis: date | None  # the base date the rule used
    note: str = ""  # why a stronger rule did not apply, when it was considered


def derive_available_at(*, market: str, freq: str, period_end: date | None,
                        filing_date: date | None = None, announcement_date: date | None = None,
                        first_seen_at: datetime | None = None, retrieved_at: datetime | None = None,
                        sessions: Sessions | None = None) -> Availability:
    """``available_at`` and its quality for one statement row (rules in the module docstring).

    ``retrieved_at`` defaults to ``first_seen_at``; it caps FILED and ANNOUNCED (a publication
    date later than our own retrieval is not believed).
    """
    _market(market)
    _freq(freq)
    sessions = sessions or WeekdaySessions()
    if period_end is None:
        return Availability(None, NONE, None, "no period end")
    seen = retrieved_at or first_seen_at
    seen_day = local_date(market, seen) if seen is not None else None
    notes = []

    if filing_date is not None and FILED_ALLOWED[market]:
        if filing_date <= period_end:
            notes.append("filing date not after period end")
        elif seen_day is not None and filing_date > seen_day:
            notes.append("filing date after our retrieval")
        else:
            return Availability(open_after(market, filing_date, sessions), FILED, filing_date)
    if announcement_date is not None:
        if announcement_date <= period_end:
            notes.append("announcement not after period end")
        elif seen_day is not None and announcement_date > seen_day:
            notes.append("announcement after our retrieval")
        else:
            return Availability(open_after(market, announcement_date, sessions), ANNOUNCED, announcement_date,
                                "; ".join(notes))
    if first_seen_at is not None:
        first_day = local_date(market, first_seen_at)
        window = FIRST_SEEN_WINDOW_DAYS[(market, freq)]
        if period_end < first_day <= period_end + timedelta(days=window):
            return Availability(open_after(market, first_day, sessions), FIRST_SEEN, first_day, "; ".join(notes))
        notes.append(f"first seen {(first_day - period_end).days} days after period end (window {window})")
    base = period_end + timedelta(days=ESTIMATED_LAG_DAYS[(market, freq)])
    return Availability(open_after(market, base, sessions), ESTIMATED, base, "; ".join(notes))


def revision_floor(market: str, first_seen_at: datetime, sessions: Sessions | None = None) -> datetime:
    """A version first seen at ``first_seen_at`` is usable from the next session's open, no earlier."""
    return open_after(market, local_date(market, first_seen_at), sessions or WeekdaySessions())


def available_after_period_end_problem(row: Mapping[str, Any]) -> str | None:
    """Row rule for the fundamentals table: ``available_at`` (UTC) falls on a date after ``period_end``.

    Session opens in both markets fall on the same calendar date in UTC as in exchange time
    (NSE 03:45 UTC, US 13:30/14:30 UTC), so the UTC date is the exchange date here.
    """
    available_at, period_end = row.get("available_at"), row.get("period_end")
    if available_at is None or period_end is None:
        return None
    if available_at.astimezone(UTC).date() <= period_end:
        return f"available_at {available_at.isoformat()} is not after period_end {period_end}"
    return None


def is_eligible(quality: str, opt_in: Iterable[str] = ()) -> bool:
    return quality in ELIGIBLE_BY_DEFAULT or quality in set(opt_in)


# ── values_hash and revisions (E15-S2) ───────────────────────────────────────
HASH_VERSION = "vh1"


def _canon_number(value: Any) -> str | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    if not math.isfinite(number):
        return None
    if number.is_integer() and abs(number) < 2**63:
        return str(int(number))
    return repr(number)


def hash_payload(row: Mapping[str, Any], line_items: Sequence[str]) -> dict[str, str]:
    """What ``values_hash`` covers: ``{name: canonical number}`` for every core line item that is
    set and every number in ``extra``, plus ``reported_currency``. Exposed for the re-pull comparison.

    An integral float and the same integer encode alike (10.0 == 10), so the JSON endpoint and the
    CSV bulk file hash alike for the same values. Core names and ``extra`` keys cannot collide:
    ``extra`` keys are prefixed ``x.``.
    """
    payload: dict[str, str] = {}
    for name in line_items:
        canon = _canon_number(row.get(name))
        if canon is not None:
            payload[name] = canon
    extra = row.get("extra")
    if isinstance(extra, str):
        extra = json.loads(extra) if extra.strip() else {}
    for key, value in (extra or {}).items():
        canon = _canon_number(value)
        if canon is not None:
            payload[f"x.{key}"] = canon
    payload["reported_currency"] = str(row.get("reported_currency") or "")
    return payload


def values_hash(row: Mapping[str, Any], line_items: Sequence[str]) -> str:
    """``vh1:`` + SHA-256 of the sorted canonical payload."""
    encoded = json.dumps(sorted(hash_payload(row, line_items).items()), separators=(",", ":"))
    return f"{HASH_VERSION}:{hashlib.sha256(encoded.encode()).hexdigest()}"


@dataclass(frozen=True)
class Observation:
    """One sight of one period in one build."""

    first_seen_at: datetime
    values_hash: str
    source: str  # build id (or any label) — the tie-break after first_seen_at
    row: Mapping[str, Any]


@dataclass(frozen=True)
class Version:
    revision: int
    first_seen_at: datetime
    values_hash: str
    source: str
    available_at: datetime | None
    quality: str
    row: Mapping[str, Any]


def number_revisions(observations: Iterable[Observation], *, market: str,
                     sessions: Sessions | None = None) -> list[Version]:
    """Observations of ONE period -> its revisions, oldest first.

    Ordered by (first_seen_at, source). An observation with the same hash as the one before it is
    the same version and is dropped (a value that changes and later changes back is three
    versions). Revision 0 keeps the row's own ``available_at``/quality. A later revision is usable
    only from ``revision_floor(first_seen_at)``; when that is later than the row's own
    ``available_at`` it replaces it and the quality becomes FIRST_SEEN.
    """
    ordered = sorted(observations, key=lambda o: (o.first_seen_at, o.source))
    versions: list[Version] = []
    for obs in ordered:
        if versions and versions[-1].values_hash == obs.values_hash:
            continue
        available_at, quality = obs.row.get("available_at"), obs.row.get("available_at_quality", NONE)
        if versions:
            floor = revision_floor(market, obs.first_seen_at, sessions)
            if available_at is None or floor > available_at:
                available_at, quality = floor, FIRST_SEEN
        versions.append(Version(len(versions), obs.first_seen_at, obs.values_hash, obs.source,
                                available_at, quality, obs.row))
    return versions


def pick_as_of(versions: Sequence[Version], cutoff: datetime, *,
               allowed: Callable[[Version], bool] = lambda v: is_eligible(v.quality)) -> Version | None:
    """The highest revision with ``available_at <= cutoff`` that ``allowed`` accepts, or None."""
    best = None
    for version in versions:
        if version.available_at is not None and version.available_at <= cutoff and allowed(version):
            best = version
    return best
