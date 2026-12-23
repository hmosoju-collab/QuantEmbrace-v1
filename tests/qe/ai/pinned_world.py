"""Test helpers: pin a synthetic lake the way the corrected lake is pinned.

A pinned artifact = a dataset directory + a snapshot manifest (whose scope names a
session-calendar version and digest) + that calendar file under governance/calendars.
"""

from datetime import date, timedelta
from pathlib import Path

from qe.data.session_calendar import SessionCalendar, SessionInfo, save_calendar
from qe.data.snapshot import create_snapshot


def make_calendar(
    version: str,
    *,
    start: date = date(2020, 1, 1),
    end: date = date(2030, 12, 31),
    holidays: frozenset[date] = frozenset(),
    special: frozenset[date] = frozenset(),
    unverified: frozenset[date] = frozenset(),
    unknown: frozenset[date] = frozenset(),
) -> SessionCalendar:
    """Mon-Fri sessions except ``holidays``; ``special`` dates are sessions (any day);
    ``unverified`` / ``unknown`` dates are not settled. Every date is explicit."""
    entries, d = [], start
    while d <= end:
        if d in unknown:
            e = SessionInfo(d, False, "HOLIDAY", None, "test", "t", version, "UNKNOWN", "TEST_UNKNOWN")
        elif d in unverified:
            e = SessionInfo(d, False, "HOLIDAY", None, "test", "t", version, "UNVERIFIED", "TEST_UNVERIFIED")
        elif d in special:
            e = SessionInfo(d, True, "SPECIAL", d, "test", "t", version, "CONFIRMED", "TEST_SPECIAL")
        elif d.weekday() < 5 and d not in holidays:
            e = SessionInfo(d, True, "REGULAR", d, "test", "t", version, "CONFIRMED", "TEST_SESSION")
        else:
            reason = "TEST_HOLIDAY" if d in holidays else "TEST_WEEKEND"
            e = SessionInfo(d, False, "HOLIDAY", None, "test", "t", version, "CONFIRMED", reason)
        entries.append(e)
        d += timedelta(days=1)
    return SessionCalendar(version, (start, end), entries, {"synthetic": True})


def pin(base: Path, lake_name: str = "lake", version: str = "t1", calendar=None) -> dict:
    """Snapshot ``base/<lake_name>`` against a saved calendar; return a data_source mapping."""
    cal = calendar or make_calendar(version)
    save_calendar(cal, base)
    root = base / lake_name
    manifest = create_snapshot(
        root,
        sorted(root.rglob("*.parquet")),
        {"calendar_version": cal.version, "calendar_digest": cal.digest},
    )
    return {
        "dataset": lake_name,
        "lake_root": lake_name,
        "snapshot_id": manifest["snapshot_id"],
        "calendar_version": cal.version,
    }
