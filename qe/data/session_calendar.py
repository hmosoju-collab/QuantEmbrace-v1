"""Versioned exchange-session calendar (NSE) — which dates are real trading sessions.

A date is a session only when the calendar says so AND is sure: every entry
carries a status. The calendar never assumes "Monday-Friday means trading day"
and never assumes "not listed means holiday":

  CONFIRMED   evidence settles the date (a session, or a confirmed non-session)
  UNVERIFIED  there is evidence, but it does not settle it (e.g. a suspected
              weekend special session whose file was never requested)
  UNKNOWN     no evidence, or outside the calendar's coverage

``is_session`` answers only for CONFIRMED dates and raises CalendarUnknown
otherwise (fail closed). ``session_info`` never raises for a date: it returns the
entry, or an UNKNOWN entry for a date the calendar does not cover.

Calendars are immutable, versioned files (``governance/calendars/nse-session-<version>.json``)
whose entries are covered by a SHA-256 digest that is re-checked on load; a changed
classification is a NEW version, never an edit.
"""

from collections.abc import Iterable
from dataclasses import asdict, dataclass
from datetime import date, timedelta
from functools import lru_cache
import hashlib
import json
from pathlib import Path
from typing import Any

SCHEMA = "nse_session_calendar/1"
CALENDAR_DIR = Path("governance") / "calendars"
STATUSES = ("CONFIRMED", "UNVERIFIED", "UNKNOWN")
SESSION_TYPES = ("REGULAR", "SPECIAL", "HOLIDAY")


class CalendarError(RuntimeError):
    pass


class CalendarUnknown(CalendarError):
    """The calendar cannot answer for this date (UNVERIFIED, UNKNOWN or out of coverage)."""


@dataclass(frozen=True)
class SessionInfo:
    calendar_date: date
    is_session: bool
    session_type: str  # REGULAR | SPECIAL | HOLIDAY
    governing_session_date: date | None  # itself for a session, else the previous session
    source: str
    source_reference: str
    calendar_version: str
    status: str  # CONFIRMED | UNVERIFIED | UNKNOWN
    reason_code: str

    def __post_init__(self) -> None:
        if self.status not in STATUSES:
            raise CalendarError(f"{self.calendar_date}: bad status {self.status!r}")
        if self.session_type not in SESSION_TYPES:
            raise CalendarError(f"{self.calendar_date}: bad session_type {self.session_type!r}")
        if self.is_session and (self.status != "CONFIRMED" or self.session_type == "HOLIDAY"):
            raise CalendarError(
                f"{self.calendar_date}: a session must be CONFIRMED and REGULAR/SPECIAL"
            )
        if self.is_session and self.governing_session_date != self.calendar_date:
            raise CalendarError(f"{self.calendar_date}: a session governs itself")

    def to_json(self) -> dict[str, Any]:
        d = asdict(self)
        d["calendar_date"] = self.calendar_date.isoformat()
        d["governing_session_date"] = (
            self.governing_session_date.isoformat() if self.governing_session_date else None
        )
        return d

    @classmethod
    def from_json(cls, d: dict[str, Any]) -> "SessionInfo":
        gov = d["governing_session_date"]
        return cls(
            calendar_date=date.fromisoformat(d["calendar_date"]),
            is_session=bool(d["is_session"]),
            session_type=d["session_type"],
            governing_session_date=date.fromisoformat(gov) if gov else None,
            source=d["source"],
            source_reference=d["source_reference"],
            calendar_version=d["calendar_version"],
            status=d["status"],
            reason_code=d["reason_code"],
        )


def entries_digest(version: str, coverage: tuple[date, date], entries: Iterable[SessionInfo]) -> str:
    """Content hash of the calendar: version, coverage and every entry, in date order."""
    payload = {
        "calendar_version": version,
        "coverage": [coverage[0].isoformat(), coverage[1].isoformat()],
        "entries": [e.to_json() for e in sorted(entries, key=lambda e: e.calendar_date)],
    }
    blob = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


class SessionCalendar:
    def __init__(
        self,
        version: str,
        coverage: tuple[date, date],
        entries: Iterable[SessionInfo],
        provenance: dict[str, Any] | None = None,
    ):
        self.version = version
        self.coverage = coverage
        self.provenance = dict(provenance or {})
        self._by_date: dict[date, SessionInfo] = {}
        for e in entries:
            if e.calendar_version != version:
                raise CalendarError(f"{e.calendar_date}: entry is for {e.calendar_version}, not {version}")
            if e.calendar_date in self._by_date:
                raise CalendarError(f"duplicate calendar entry for {e.calendar_date}")
            if not coverage[0] <= e.calendar_date <= coverage[1]:
                raise CalendarError(f"{e.calendar_date} is outside coverage {coverage}")
            self._by_date[e.calendar_date] = e
        self.digest = entries_digest(version, coverage, self._by_date.values())

    # -- queries ------------------------------------------------------------

    def session_info(self, d: date) -> SessionInfo:
        """The entry for ``d``; an UNKNOWN entry if the calendar does not cover it."""
        e = self._by_date.get(d)
        if e is not None:
            return e
        return SessionInfo(
            calendar_date=d,
            is_session=False,
            session_type="HOLIDAY",
            governing_session_date=None,
            source="none",
            source_reference=f"outside coverage {self.coverage[0]}..{self.coverage[1]} or no entry",
            calendar_version=self.version,
            status="UNKNOWN",
            reason_code="NOT_COVERED",
        )

    def is_session(self, d: date) -> bool:
        e = self.session_info(d)
        if e.status != "CONFIRMED":
            raise CalendarUnknown(
                f"{d}: calendar {self.version} is {e.status} ({e.reason_code}) — refusing to guess"
            )
        return e.is_session

    def sessions_between(self, start: date, end: date, *, strict: bool = True) -> list[date]:
        """Confirmed sessions in [start, end], inclusive, in order.

        ``strict`` (default) fails closed: any date in the range that is not
        CONFIRMED raises CalendarUnknown. ``strict=False`` returns only the
        confirmed sessions and ignores unsettled dates (diagnostics only)."""
        if end < start:
            return []
        out: list[date] = []
        d = start
        while d <= end:
            e = self.session_info(d)
            if e.status != "CONFIRMED":
                if strict:
                    raise CalendarUnknown(
                        f"{d}: calendar {self.version} is {e.status} ({e.reason_code}) "
                        f"inside {start}..{end} — refusing to count sessions"
                    )
            elif e.is_session:
                out.append(d)
            d += timedelta(days=1)
        return out

    def sessions_after(self, actual: date, requested: date, *, strict: bool = True) -> int:
        """Sessions in (actual, requested] — the staleness of data dated ``actual``
        against a request for ``requested`` (0 when the data is current)."""
        return len(self.sessions_between(actual + timedelta(days=1), requested, strict=strict))

    def entries(self) -> list[SessionInfo]:
        return [self._by_date[d] for d in sorted(self._by_date)]

    # -- persistence --------------------------------------------------------

    def to_json(self) -> dict[str, Any]:
        return {
            "schema": SCHEMA,
            "calendar_version": self.version,
            "coverage": [self.coverage[0].isoformat(), self.coverage[1].isoformat()],
            "provenance": self.provenance,
            "digest": self.digest,
            "entries": [e.to_json() for e in self.entries()],
        }

    @classmethod
    def from_json(cls, raw: dict[str, Any]) -> "SessionCalendar":
        if raw.get("schema") != SCHEMA:
            raise CalendarError(f"unsupported calendar schema {raw.get('schema')!r}")
        cov = raw["coverage"]
        cal = cls(
            raw["calendar_version"],
            (date.fromisoformat(cov[0]), date.fromisoformat(cov[1])),
            [SessionInfo.from_json(e) for e in raw["entries"]],
            raw.get("provenance"),
        )
        if cal.digest != raw.get("digest"):
            raise CalendarError(
                f"calendar {cal.version} digest mismatch (file says {raw.get('digest')}, "
                f"content is {cal.digest}) — the file was edited"
            )
        return cal


def calendar_path(version: str, base_dir: str | Path = ".") -> Path:
    return Path(base_dir) / CALENDAR_DIR / f"nse-session-{version}.json"


def save_calendar(cal: SessionCalendar, base_dir: str | Path = ".") -> Path:
    """Write a calendar version once. An existing version is never overwritten."""
    path = calendar_path(cal.version, base_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "x", encoding="utf-8") as fh:  # "x": fail if it exists
        fh.write(json.dumps(cal.to_json(), indent=1, sort_keys=True) + "\n")
    return path


def read_calendar(path: str | Path) -> SessionCalendar:
    return SessionCalendar.from_json(json.loads(Path(path).read_text(encoding="utf-8")))


@lru_cache(maxsize=8)
def _load(version: str, base_dir: str) -> SessionCalendar:
    path = calendar_path(version, base_dir)
    if not path.exists():
        raise CalendarUnknown(f"no calendar version {version!r} at {path}")
    return read_calendar(path)


def load_calendar(version: str, base_dir: str | Path = ".") -> SessionCalendar:
    return _load(version, str(Path(base_dir)))


# Convenience functions keyed by calendar_version, as the lake and guards use them.


def session_info(d: date, calendar_version: str, base_dir: str | Path = ".") -> SessionInfo:
    return load_calendar(calendar_version, base_dir).session_info(d)


def is_session(d: date, calendar_version: str, base_dir: str | Path = ".") -> bool:
    return load_calendar(calendar_version, base_dir).is_session(d)


def sessions_between(
    start: date, end: date, calendar_version: str, base_dir: str | Path = ".", *, strict: bool = True
) -> list[date]:
    return load_calendar(calendar_version, base_dir).sessions_between(start, end, strict=strict)
