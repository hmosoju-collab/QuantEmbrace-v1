#!/usr/bin/env python3
"""NSE session calendar v2, the CONSERVATIVE option of E03-S2 section 5 (operator-approved 2026-12-22).

    python scripts/backtest/build_nse_calendar_v2.py show     # digest and change counts; writes nothing
    python scripts/backtest/build_nse_calendar_v2.py verify   # re-check every change against local data
    python scripts/backtest/build_nse_calendar_v2.py build    # write governance/calendars/nse-session-v2.json

v2 is calendar v1 with a declared list of changes; every other entry is v1's, word for word. v1 is
never edited, and nothing is switched to v2 here: the qe configs, ``build_corrected_lake.py``,
``pit.py`` and the curators keep reading v1 until a person decides otherwise.

What changes (docs/fmp/evidence/E03-S2-calendar-investigation.md section 5, conservative rows):

    SPECIAL_NSE_FILE   5 sessions NSE's own file proves: a raw file requested for a later date is
                       printed with this date, and NSE's PREV_CLOSE matches on both sides of it
                       (previous session -> it -> next session). CONFIRMED SPECIAL.
    NSE_SETTLED        the 11 other dates around those 5 sessions (6 weekend, 5 weekday). Once the
                       session is admitted, v1's own rule settles them: continuity holds across
                       each side, so nothing traded on them. CONFIRMED HOLIDAY, v1's reason codes.
    GAP_HOLIDAY        14 dates in the 2019-08-24 .. 2019-09-30 gap (12 weekend, 2019-09-02,
                       2019-09-10): no NSE file, BSE (XBOM) closed, no FMP bar for any of 7 names
                       while FMP has fresh bars for all 7 on the 24 XBOM sessions. NSE's own data
                       says nothing per day here; the operator accepted outside sources for these
                       holidays (section 5, "Who decides: Operator"). CONFIRMED HOLIDAY.
    TYPE_CHANGE        3 CONFIRMED REGULAR sessions that were short muhurat sessions (EQ volume
                       25-30% of the surrounding median). CONFIRMED SPECIAL; still a session.

Held back (left exactly as in v1), though section 5 lists them among the 23 weekend holidays:

    2020-02-02, 2023-11-11, 2024-03-03, 2025-02-02, 2026-01-31. Each is the other day of a weekend
    in which NSE's PREV_CLOSE proves one session, and the special session on the other day is
    FMP-located (kept UNVERIFIED). Confirming the holiday would confirm FMP's location of the
    session by elimination, which the conservative option leaves to governance.

Not changed: the 29 FMP-located sessions (24 weekdays in the 2019 gap, 5 weekend sessions) stay as
in v1 (UNKNOWN or UNVERIFIED). v1's schema has session_type, but on a non-session entry it is
always HOLIDAY, so no session type is attached to them.

``build`` and ``show`` need only the committed v1 file. ``verify`` reads raw Bhavcopy files, the
corrected lake ``lake_v2/nse-cal-v1``, the FMP probe and exchange_calendars XBOM; it opens no
iCloud-evicted file (it stops with a list) and makes no network call. Nothing writes under
``backtest-data/``.
"""

from __future__ import annotations

import argparse
from collections import Counter
from dataclasses import dataclass, replace
from datetime import date, timedelta
import hashlib
import io
from pathlib import Path
import sys
from typing import Any

_REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_REPO / "services"))
sys.path.insert(1, str(_REPO))

from qe.data.session_calendar import (  # noqa: E402
    CalendarError,
    SessionCalendar,
    SessionInfo,
    calendar_path,
    load_calendar,
    save_calendar,
)

V1 = "v1"
V2 = "v2"
V1_DIGEST = "6c8f9f4e99c6d8e4fc94402011f2fabd7556acc08a10bdea9b0d1731b8ed7989"
DERIVED_ON = "2026-12-22"
EVIDENCE_DOC = "docs/fmp/evidence/E03-S2-calendar-investigation.md"
TAG = "E03-S2 conservative v2"
SHORT_SESSION_SHARE = 0.35  # EQ volume below this share of the surrounding median = short session
SURROUND = 10  # sessions on each side for the surrounding median volume


def d(s: str) -> date:
    return date.fromisoformat(s)


# --- the conservative proposal, as section 5 states it (38 dates) ---------------------------------

_GAP_WEEKENDS = (
    "2019-08-24", "2019-08-25", "2019-08-31", "2019-09-01", "2019-09-07", "2019-09-08",
    "2019-09-14", "2019-09-15", "2019-09-21", "2019-09-22", "2019-09-28", "2019-09-29",
)  # fmt: skip
PROPOSED_WEEKEND_HOLIDAYS = frozenset(map(d, (
    *_GAP_WEEKENDS, "2019-10-26", "2020-02-02", "2020-11-15", "2021-11-06", "2021-11-07",
    "2023-11-11", "2024-01-21", "2024-03-03", "2024-05-19", "2025-02-02", "2026-01-31",
)))  # fmt: skip
PROPOSED_WEEKDAY_HOLIDAYS = frozenset(map(d, (
    "2019-09-02", "2019-09-10", "2019-10-28", "2020-11-16", "2021-11-05", "2024-01-22", "2024-05-20",
)))  # fmt: skip
PROPOSED_SPECIAL_NSE_FILE = frozenset(map(d, (
    "2019-10-27", "2020-11-14", "2021-11-04", "2024-01-20", "2024-05-18",
)))  # fmt: skip
PROPOSED_TYPE_CHANGES = frozenset(map(d, ("2022-10-24", "2024-11-01", "2025-10-21")))
PROPOSED_38 = (
    PROPOSED_WEEKEND_HOLIDAYS | PROPOSED_WEEKDAY_HOLIDAYS | PROPOSED_SPECIAL_NSE_FILE | PROPOSED_TYPE_CHANGES
)

# The 29 sessions only FMP (and XBOM) locate: they stay as in v1.
FMP_LOCATED_SPECIALS = frozenset(map(d, ("2020-02-01", "2023-11-12", "2024-03-02", "2025-02-01", "2026-02-01")))
FMP_LOCATED_GAP_SESSIONS = frozenset(
    x
    for x in (d("2019-08-26") + timedelta(days=i) for i in range(36))
    if x.weekday() < 5 and x not in {d("2019-09-02"), d("2019-09-10")}
)
FMP_LOCATED_29 = FMP_LOCATED_SPECIALS | FMP_LOCATED_GAP_SESSIONS

# Proposed weekend holidays that do not hold up within the conservative option (see the docstring).
HELD_BACK = {
    d("2020-02-02"): d("2020-02-01"),
    d("2023-11-11"): d("2023-11-12"),
    d("2024-03-03"): d("2024-03-02"),
    d("2025-02-02"): d("2025-02-01"),
    d("2026-01-31"): d("2026-02-01"),
}  # held-back holiday -> the FMP-located session it would locate by elimination

# --- evidence, re-checked by ``verify`` ---------------------------------------------------------


@dataclass(frozen=True)
class SpecialEvidence:
    requested_as: date  # the raw file requested for this date is printed with the special date
    eq_rows: int
    prev_session: date  # last CONFIRMED v1 session before
    next_session: date  # first CONFIRMED v1 session after
    continuity_in: float  # share of symbols: special PREV_CLOSE == previous session close
    continuity_out: float  # share of symbols: next session PREV_CLOSE == special close
    volume_share: float  # special EQ volume / median of the surrounding sessions
    fmp_fresh: int  # of 7 probe names (corroborating only)
    xbom_session: bool  # corroborating only


SPECIALS: dict[date, SpecialEvidence] = {
    d("2019-10-27"): SpecialEvidence(d("2019-10-28"), 1470, d("2019-10-25"), d("2019-10-29"), 1.0, 1.0, 0.201, 4, False),
    d("2020-11-14"): SpecialEvidence(d("2020-11-16"), 1604, d("2020-11-13"), d("2020-11-17"), 1.0, 1.0, 0.288, 1, False),
    d("2021-11-04"): SpecialEvidence(d("2021-11-05"), 1665, d("2021-11-03"), d("2021-11-08"), 1.0, 1.0, 0.233, 1, False),
    d("2024-01-20"): SpecialEvidence(d("2024-01-22"), 1792, d("2024-01-19"), d("2024-01-23"), 1.0, 1.0, 0.744, 6, True),
    d("2024-05-18"): SpecialEvidence(d("2024-05-20"), 1892, d("2024-05-17"), d("2024-05-21"), 1.0, 1.0, 0.190, 6, False),
}  # fmt: skip

TYPE_CHANGES: dict[date, float] = {  # EQ volume / median of the surrounding sessions
    d("2022-10-24"): 0.287,
    d("2024-11-01"): 0.296,
    d("2025-10-21"): 0.252,
}

GAP = (d("2019-08-23"), d("2019-10-01"))  # the v1 sessions around the 2019 gap
GAP_HOLIDAYS = frozenset(map(d, _GAP_WEEKENDS)) | {d("2019-09-02"), d("2019-09-10")}
GAP_FMP_NAMES = 7


def nse_settled_holidays() -> dict[date, tuple[date, date, date]]:
    """Every non-special date between a special session's neighbours: date -> (a, b, governing),
    where (a, b) is the continuity pair that settles it and governing is the previous session."""
    out: dict[date, tuple[date, date, date]] = {}
    for s, ev in SPECIALS.items():
        x = ev.prev_session + timedelta(days=1)
        while x < ev.next_session:
            if x != s:
                pair = (ev.prev_session, s) if x < s else (s, ev.next_session)
                out[x] = (*pair, pair[0])
            x += timedelta(days=1)
    return out


# --- the build (pure: v1 in, v2 out) ---------------------------------------------------------------


@dataclass(frozen=True)
class Change:
    day: date
    group: str  # SPECIAL_NSE_FILE | NSE_SETTLED | GAP_HOLIDAY | TYPE_CHANGE
    v1_status: str
    v1_reason: str
    entry: SessionInfo


def _raw_ref(e: SessionInfo) -> str:
    """v1's own reference to the raw file requested for a date ('no raw file' when none)."""
    return e.source_reference.split(";")[0].strip()


def _bse(is_session: bool, xbom_session: bool) -> str:
    return "bse_xc=agree" if is_session == xbom_session else "bse_xc=DISAGREE"


def changes(v1: SessionCalendar) -> list[Change]:
    out: list[Change] = []

    def add(day: date, group: str, **kw: Any) -> None:
        old = v1.session_info(day)
        new = replace(old, calendar_version=V2, **kw)
        out.append(Change(day, group, old.status, old.reason_code, new))

    for s, ev in SPECIALS.items():
        file_ref = _raw_ref(v1.session_info(ev.requested_as))
        short = ev.volume_share < SHORT_SESSION_SHARE
        add(
            s, "SPECIAL_NSE_FILE",
            is_session=True, session_type="SPECIAL", governing_session_date=s, status="CONFIRMED",
            source="nse_file_stamp+prev_close_continuity",
            reason_code="NSE_FILE_SELF_DATED_UNDER_ANOTHER_REQUEST",
            source_reference=(
                f"{file_ref} (requested for {ev.requested_as}, printed {s}, {ev.eq_rows} EQ rows); "
                f"continuity({ev.prev_session}->{s})={ev.continuity_in:.4f}; "
                f"continuity({s}->{ev.next_session})={ev.continuity_out:.4f}; "
                f"eq_volume={ev.volume_share:.3f}x surrounding median"
                + (" (short session)" if short else "")
                + f"; {_bse(True, ev.xbom_session)}; fmp={ev.fmp_fresh}/7 fresh; {TAG}"
            ),
        )  # fmt: skip
    for x, (a, b, gov) in sorted(nse_settled_holidays().items()):
        old = v1.session_info(x)
        ref = _raw_ref(old)
        s = next(s for s in SPECIALS if a <= s <= b)
        cont = SPECIALS[s].continuity_in if b == s else SPECIALS[s].continuity_out
        reason = (
            "WEEKEND_NO_SESSION_CONTINUITY" if x.weekday() >= 5
            else "HOLIDAY_STALE_FILE_CONTINUITY" if ref != "no raw file"
            else "HOLIDAY_NO_FILE_CONTINUITY"
        )  # fmt: skip
        add(
            x, "NSE_SETTLED",
            is_session=False, session_type="HOLIDAY", governing_session_date=gov, status="CONFIRMED",
            source="nse_file_stamp+prev_close_continuity", reason_code=reason,
            source_reference=(
                f"{ref}; continuity({a}->{b})={cont:.4f}; {_bse(False, False)}; fmp=0/7; "
                f"settled once the {s} session is admitted; {TAG}"
            ),
        )  # fmt: skip
    for x in sorted(GAP_HOLIDAYS):
        weekend = x.weekday() >= 5
        add(
            x, "GAP_HOLIDAY",
            is_session=False, session_type="HOLIDAY",
            # the previous session is itself unsettled (2019 gap), except right after 2019-08-23
            governing_session_date=GAP[0] if x <= d("2019-08-25") else None,
            status="CONFIRMED", source="bse_calendar+fmp_absence",
            reason_code="WEEKEND_NO_FILE_FMP_NO_BARS" if weekend else "HOLIDAY_NO_FILE_FMP_NO_BARS_XBOM_CLOSED",
            source_reference=(
                f"{v1.session_info(x).source_reference}; {_bse(False, False)}; "
                f"fmp=0/{GAP_FMP_NAMES} (fresh {GAP_FMP_NAMES}/{GAP_FMP_NAMES} on each of the 24 XBOM gap sessions); "
                f"outside sources decide this date, operator-approved {DERIVED_ON}; {TAG}"
            ),
        )  # fmt: skip
    for x, share in sorted(TYPE_CHANGES.items()):
        old = v1.session_info(x)
        add(
            x, "TYPE_CHANGE",
            session_type="SPECIAL", reason_code="NSE_FILE_SELF_DATED_SHORT_SESSION",
            source_reference=f"{old.source_reference}; eq_volume={share:.3f}x surrounding median (short session, muhurat); {TAG}",
        )  # fmt: skip
    return sorted(out, key=lambda c: c.day)


EXPECTED_V1 = {  # what each group must replace; a different v1 refuses to build
    "SPECIAL_NSE_FILE": {("UNVERIFIED", "SPECIAL_SESSION_EVIDENCE_IN_QUARANTINE"), ("UNKNOWN", "CONTINUITY_BREAK_STALE_FILE")},
    "NSE_SETTLED": {("UNVERIFIED", "CONTINUITY_BREAK_WEEKEND"), ("UNKNOWN", "CONTINUITY_BREAK_STALE_FILE")},
    "GAP_HOLIDAY": {("UNVERIFIED", "CONTINUITY_BREAK_WEEKEND"), ("UNKNOWN", "CONTINUITY_BREAK_NO_FILE")},
    "TYPE_CHANGE": {("CONFIRMED", "NSE_FILE_SELF_DATED")},
}


def build_v2(v1: SessionCalendar) -> SessionCalendar:
    if v1.version != V1 or v1.digest != V1_DIGEST:
        raise CalendarError(f"v2 is defined on calendar v1 digest {V1_DIGEST}, got {v1.version} {v1.digest}")
    ch = changes(v1)
    by_day = {c.day: c for c in ch}
    if len(by_day) != len(ch):
        raise CalendarError("a date is changed twice")
    bad = sorted(set(by_day) - PROPOSED_38) + sorted(set(by_day) & (FMP_LOCATED_29 | set(HELD_BACK)))
    if bad:
        raise CalendarError(f"changes outside the conservative set: {bad}")
    for c in ch:
        if (c.v1_status, c.v1_reason) not in EXPECTED_V1[c.group]:
            raise CalendarError(f"{c.day}: v1 is {c.v1_status} {c.v1_reason}, not what {c.group} replaces")
    entries = [by_day[e.calendar_date].entry if e.calendar_date in by_day else replace(e, calendar_version=V2)
               for e in v1.entries()]  # fmt: skip
    groups = Counter(c.group for c in ch)
    prov = {
        **v1.provenance,
        "derived_from": {"calendar_version": V1, "digest": V1_DIGEST},
        "derived_on": DERIVED_ON,
        "method": (
            "calendar v1 (" + v1.provenance.get("method", "") + ") plus the declared changes of "
            "E03-S2 section 5, conservative option; every other entry is v1's"
        ),
        "approved_by": f"operator, {DERIVED_ON} (E03-S2 section 5, conservative option)",
        "builder": "scripts/backtest/build_nse_calendar_v2.py",
        "evidence": [EVIDENCE_DOC, "docs/fmp/evidence/E03-S2-calendar-investigation-data.md",
                     "docs/fmp/evidence/E03-S2-calendar-v2.md"],
        "bse_calendar": (
            "corroborating note only (exchange_calendars XBOM); together with FMP's absence of bars it "
            "decides the 14 GAP_HOLIDAY dates (operator-approved); never decisive for a session"
        ),
        "fmp": "never decisive for a session; its absence of bars decides only the 14 GAP_HOLIDAY dates",
        "changes_from_v1": {
            "total": len(ch),
            "by_group": dict(sorted(groups.items())),
            "weekend_holidays": sum(1 for c in ch if not c.entry.is_session and c.day.weekday() >= 5),
            "weekday_holidays": sum(1 for c in ch if not c.entry.is_session and c.day.weekday() < 5),
            "special_sessions_nse_file": groups["SPECIAL_NSE_FILE"],
            "regular_to_special_type": groups["TYPE_CHANGE"],
            "dates": [
                {"date": c.day.isoformat(), "group": c.group, "v1": f"{c.v1_status} {c.v1_reason}",
                 "v2": f"{c.entry.status} {c.entry.session_type} {c.entry.reason_code}"}
                for c in ch
            ],
        },
        "held_back_from_the_proposal": {
            x.isoformat(): f"would locate the FMP-located {s} session by elimination; stays as in v1"
            for x, s in sorted(HELD_BACK.items())
        },
        "unchanged_fmp_located_sessions": sorted(x.isoformat() for x in FMP_LOCATED_29),
        "session_type_on_unsettled_entries": "not attached: v1's schema types a non-session as HOLIDAY",
    }
    return SessionCalendar(V2, v1.coverage, entries, prov)


def diff(a: SessionCalendar, b: SessionCalendar) -> list[date]:
    """Dates whose entry differs between two calendars, ignoring calendar_version."""
    keys = ("is_session", "session_type", "governing_session_date", "source", "source_reference",
            "status", "reason_code")  # fmt: skip
    days = {e.calendar_date for e in a.entries()} | {e.calendar_date for e in b.entries()}
    return sorted(
        x for x in days
        if any(getattr(a.session_info(x), k) != getattr(b.session_info(x), k) for k in keys)
    )  # fmt: skip


# --- verify: re-check the evidence against local data ---------------------------------------------


def verify() -> list[str]:  # pragma: no cover - needs backtest-data
    """Recompute every evidence number from local files; return the mismatches (empty = all hold)."""
    import exchange_calendars as xcals
    import pandas as pd
    import pyarrow.parquet as pq

    sys.path.insert(2, str(_REPO / "scripts" / "backtest"))
    from backtesting import eviction
    import nse_calendar_investigation as inv

    from qe.data.session_ingest import eq_close_prev, read_source_dates

    data = _REPO / "backtest-data"
    raw_root = data / "raw" / "bhavcopy"
    lake_root = data / "lake_v2" / "nse-cal-v1" / "ohlcv" / "market=NSE" / "segment=EQ"
    v1 = load_calendar(V1, _REPO)
    sessions = sorted(e.calendar_date for e in v1.entries() if e.is_session)
    problems: list[str] = []

    def check(what: str, got: Any, want: Any) -> None:
        ok = abs(got - want) < 6e-4 if isinstance(want, float) else got == want
        if not ok:
            problems.append(f"{what}: evidence {got!r}, declared {want!r}")

    years = sorted({x.year for x in [*SPECIALS, *TYPE_CHANGES]} | {s.next_session.year for s in SPECIALS.values()})
    files = sorted(f for y in years for f in lake_root.glob(f"symbol=*/interval=1d/year={y}/part-0.parquet"))
    eviction.require_local(files, download=False, root=data)
    lake = pd.concat(
        [pq.ParquetFile(f).read(columns=["timestamp", "symbol", "close", "prev_close", "volume"]).to_pandas()
         for f in files], ignore_index=True,
    )  # fmt: skip
    lake["date"] = lake["timestamp"].dt.tz_convert("Asia/Kolkata").dt.date
    vol = lake.groupby("date")["volume"].sum()

    def surround_median(x: date) -> float:
        before = [s for s in sessions if s < x][-SURROUND:]
        after = [s for s in sessions if s > x][:SURROUND]
        return float(vol.reindex(before + after).dropna().median())

    def raw_bytes(ref: str) -> bytes:
        path = raw_root / ref.split("#")[0]
        eviction.require_local([path], download=False, root=data)
        b = path.read_bytes()
        check(f"{ref} sha256", hashlib.sha256(b).hexdigest()[:16], ref.split("#sha256=")[1])
        return b

    xbom = {t.date() for t in xcals.get_calendar("XBOM").sessions_in_range(GAP[0].isoformat(), "2026-09-30")}
    names, index = inv.probe_series()

    def fmp(x: date) -> tuple[int, int]:
        ev = inv.fmp_evidence(x.isoformat(), names, index)
        return ev["fmp_names_with_bar"], ev["fmp_names_fresh"]

    for s, ev in SPECIALS.items():
        check(f"{s} prev session", max(x for x in sessions if x < s), ev.prev_session)
        check(f"{s} next session", min(x for x in sessions if x > s), ev.next_session)
        b = raw_bytes(_raw_ref(v1.session_info(ev.requested_as)))
        check(f"{s} printed date of the file requested for {ev.requested_as}", read_source_dates(b), (s,))
        cp = eq_close_prev(b)
        check(f"{s} EQ rows", len(cp), ev.eq_rows)
        p = lake[lake["date"] == ev.prev_session].set_index("symbol")
        n = lake[lake["date"] == ev.next_session].set_index("symbol")
        i1, i2 = cp.index.intersection(p.index), cp.index.intersection(n.index)
        check(f"{s} continuity in", float((cp.loc[i1, "prev"] == p.loc[i1, "close"].round(2)).mean()), ev.continuity_in)
        check(f"{s} continuity out", float((n.loc[i2, "prev_close"].round(2) == cp.loc[i2, "close"]).mean()), ev.continuity_out)
        df = pd.read_csv(io.BytesIO(b), skipinitialspace=True)
        df.columns = [str(c).strip() for c in df.columns]
        eq_vol = float(df[df["SERIES"].astype(str).str.strip() == "EQ"]["TTL_TRD_QNTY"].sum())
        check(f"{s} volume share", round(eq_vol / surround_median(s), 3), ev.volume_share)
        check(f"{s} xbom", s in xbom, ev.xbom_session)
        check(f"{s} fmp fresh", fmp(s)[1], ev.fmp_fresh)
        check(f"{s} lake rows (a session not yet in the lake)", int((lake["date"] == s).sum()), 0)
    for x, (_a, _b, _gov) in nse_settled_holidays().items():
        check(f"{x} xbom", x in xbom, False)
        check(f"{x} fmp bars", fmp(x)[0], 0)
        ref = _raw_ref(v1.session_info(x))
        if ref != "no raw file":
            printed = read_source_dates(raw_bytes(ref))
            check(f"{x} stale file printed before it", len(printed) == 1 and printed[0] < x, True)
    for x in GAP_HOLIDAYS:
        check(f"{x} raw file", sorted(raw_root.glob(f"ingest_date=*/sec_bhavdata_full_{x:%d%m%Y}.csv")), [])
        check(f"{x} xbom", x in xbom, False)
        check(f"{x} fmp bars", fmp(x)[0], 0)
    gap_xbom = sorted(x for x in xbom if GAP[0] < x < GAP[1])
    check("2019 gap XBOM sessions", gap_xbom, sorted(FMP_LOCATED_GAP_SESSIONS))
    for x in gap_xbom:
        check(f"{x} fmp fresh (gap session)", fmp(x)[1], GAP_FMP_NAMES)
    for x, share in TYPE_CHANGES.items():
        check(f"{x} volume share", round(float(vol[x]) / surround_median(x), 3), share)
    for x, s in HELD_BACK.items():  # the reason they are held back: FMP alone places the session
        check(f"{x}/{s} share a weekend", abs((x - s).days), 1)
        check(f"{s} fmp fresh", fmp(s)[1] >= 4, True)
    return problems


# --- CLI ------------------------------------------------------------------------------------------


def _summary(v2: SessionCalendar, v1: SessionCalendar) -> str:
    ch = v2.provenance["changes_from_v1"]
    lines = [f"calendar v2 digest {v2.digest}", f"  coverage {v2.coverage[0]} .. {v2.coverage[1]}",
             f"  changed dates {len(diff(v1, v2))} (declared {ch['total']}): {ch['by_group']}",
             f"  weekend holidays {ch['weekend_holidays']}, weekday holidays {ch['weekday_holidays']}, "
             f"special (NSE file) {ch['special_sessions_nse_file']}, REGULAR->SPECIAL {ch['regular_to_special_type']}",
             f"  held back from the proposal: {', '.join(v2.provenance['held_back_from_the_proposal'])}"]  # fmt: skip
    c = Counter((e.status, e.session_type) for e in v2.entries())
    lines += [f"  {n:5d}  {k}" for k, n in sorted(c.items())]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("command", choices=("show", "verify", "build"))
    a = p.parse_args(argv)
    v1 = load_calendar(V1, _REPO)
    if a.command == "verify":
        from backtesting.eviction import EvictedFilesError

        try:
            problems = verify()
        except EvictedFilesError as exc:  # evicted files stop the run with their list
            print(exc, file=sys.stderr)
            return 1
        for m in problems:
            print("MISMATCH", m)
        print("all evidence holds" if not problems else f"{len(problems)} mismatches")
        return 1 if problems else 0
    v2 = build_v2(v1)
    print(_summary(v2, v1))
    if a.command == "build":
        if calendar_path(V2, _REPO).exists():
            print(f"{calendar_path(V2, _REPO)} exists; a calendar version is never overwritten", file=sys.stderr)
            return 1
        print(f"written: {save_calendar(v2, _REPO)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
