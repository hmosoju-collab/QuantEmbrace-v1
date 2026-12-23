"""NSE session calendar v2, conservative option of E03-S2 section 5 (``governance/calendars/nse-session-v2.json``).

What is proven:
    * v2 loads through the unchanged ``session_calendar`` loader and its digest verifies
    * v1 is unchanged: same digest, same file, still the default everywhere it was
    * every changed date is one of the 38 proposed, carries its evidence and a v2 source
    * no FMP-located session is CONFIRMED; the 5 held-back weekend dates are exactly as in v1
    * the builder reproduces the committed v2 from v1 alone (offline)
    * the strict session functions now answer around the NSE-filed special sessions and still
      refuse around the FMP-located ones

Offline: reads only the two committed calendar files.
"""

from __future__ import annotations

from datetime import date
import hashlib
import inspect
import json
from pathlib import Path
import sys

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "scripts" / "backtest"))

import build_nse_calendar_v2 as b  # noqa: E402

from qe.data.session_calendar import (  # noqa: E402
    CalendarUnknown,
    SessionCalendar,
    calendar_path,
    load_calendar,
    read_calendar,
)

V1_FILE = REPO / "governance" / "calendars" / "nse-session-v1.json"
V2_FILE = REPO / "governance" / "calendars" / "nse-session-v2.json"


def d(s: str) -> date:
    return date.fromisoformat(s)


@pytest.fixture(scope="module")
def v1() -> SessionCalendar:
    return load_calendar("v1", REPO)


@pytest.fixture(scope="module")
def v2() -> SessionCalendar:
    return load_calendar("v2", REPO)


def test_v2_loads_and_its_digest_verifies(v2, v1):
    raw = json.loads(V2_FILE.read_text(encoding="utf-8"))
    assert v2.version == "v2" and v2.digest == raw["digest"] == read_calendar(V2_FILE).digest
    assert v2.coverage == v1.coverage and len(v2.entries()) == len(v1.entries())
    assert calendar_path("v2", REPO) == V2_FILE
    assert v2.provenance["derived_from"] == {"calendar_version": "v1", "digest": b.V1_DIGEST}


def test_v1_is_unchanged(v1):
    assert v1.digest == b.V1_DIGEST == json.loads(V1_FILE.read_text(encoding="utf-8"))["digest"]
    assert v1.version == "v1" and len(v1.entries()) == 2596


def test_the_readers_still_default_to_v1():
    from backtesting import pit

    assert inspect.signature(pit.nse_calendar_sessions).parameters["version"].default == "v1"


def test_every_changed_date_is_one_of_the_38_and_has_evidence(v1, v2):
    changed = b.diff(v1, v2)
    assert len(b.PROPOSED_38) == 38
    assert set(changed) <= b.PROPOSED_38
    assert set(changed) == b.PROPOSED_38 - set(b.HELD_BACK)
    assert len(changed) == 33
    for x in changed:
        old, new = v1.session_info(x), v2.session_info(x)
        assert new.status == "CONFIRMED", x
        assert b.TAG in new.source_reference and new.source_reference != old.source_reference, x
        assert new.reason_code != old.reason_code, x
        assert new.source_reference.startswith(old.source_reference.split(";")[0]) or x in b.SPECIALS, x
    listed = {r["date"] for r in v2.provenance["changes_from_v1"]["dates"]}
    assert listed == {x.isoformat() for x in changed}


def test_change_counts_per_type(v1, v2):
    changed = b.diff(v1, v2)
    hol = [x for x in changed if not v2.session_info(x).is_session]
    assert sum(1 for x in hol if x.weekday() >= 5) == 18  # 23 proposed, 5 held back
    assert sum(1 for x in hol if x.weekday() < 5) == 7
    special = [x for x in changed if v2.session_info(x).is_session and not v1.session_info(x).is_session]
    assert sorted(special) == sorted(b.PROPOSED_SPECIAL_NSE_FILE)
    retyped = [x for x in changed if v1.session_info(x).is_session]
    assert sorted(retyped) == sorted(b.PROPOSED_TYPE_CHANGES)
    for x in retyped:
        assert (v1.session_info(x).session_type, v2.session_info(x).session_type) == ("REGULAR", "SPECIAL")
        assert v2.is_session(x)


def test_no_fmp_located_session_is_confirmed(v1, v2):
    assert len(b.FMP_LOCATED_29) == 29
    for x in b.FMP_LOCATED_29:
        e = v2.session_info(x)
        assert e.status != "CONFIRMED" and not e.is_session, x
        assert x not in b.diff(v1, v2)


def test_held_back_weekend_dates_stay_as_in_v1(v1, v2):
    for x, s in b.HELD_BACK.items():
        assert x in b.PROPOSED_WEEKEND_HOLIDAYS and s in b.FMP_LOCATED_SPECIALS
        assert v2.session_info(x).status == v1.session_info(x).status == "UNVERIFIED"
        with pytest.raises(CalendarUnknown):
            v2.is_session(x)


def test_builder_reproduces_the_committed_v2(v1, v2):
    rebuilt = b.build_v2(v1)
    assert rebuilt.digest == v2.digest
    assert rebuilt.to_json() == json.loads(V2_FILE.read_text(encoding="utf-8"))


def test_builder_refuses_a_different_v1(v1):
    other = SessionCalendar("v1", v1.coverage, v1.entries()[:-1], v1.provenance)
    with pytest.raises(Exception, match="defined on calendar v1 digest"):
        b.build_v2(other)


def test_sessions_and_holidays_are_consistent(v2):
    for e in v2.entries():
        if e.status == "CONFIRMED" and not e.is_session and e.governing_session_date is not None:
            g = v2.session_info(e.governing_session_date)
            assert g.is_session and g.status == "CONFIRMED", e.calendar_date
    for s in b.SPECIALS:
        e = v2.session_info(s)
        assert (e.is_session, e.session_type, e.governing_session_date) == (True, "SPECIAL", s)


def test_strict_functions_answer_around_nse_filed_sessions(v1, v2):
    with pytest.raises(CalendarUnknown):
        v1.sessions_between(d("2019-10-25"), d("2019-10-29"))
    assert v2.sessions_between(d("2019-10-25"), d("2019-10-29")) == [d("2019-10-25"), d("2019-10-27"), d("2019-10-29")]
    assert v2.sessions_between(d("2021-11-03"), d("2021-11-08")) == [d("2021-11-03"), d("2021-11-04"), d("2021-11-08")]
    assert v2.sessions_after(d("2024-01-19"), d("2024-01-23")) == 2
    # FMP-located sessions still fail closed
    with pytest.raises(CalendarUnknown):
        v2.sessions_between(d("2020-01-31"), d("2020-02-03"))
    with pytest.raises(CalendarUnknown):
        v2.sessions_between(d("2019-08-23"), d("2019-10-01"))


def test_v1_file_bytes_untouched_by_the_build():
    # the committed v1 file is the one git has; the builder only reads it
    import subprocess

    head = subprocess.run(
        ["git", "show", "HEAD:governance/calendars/nse-session-v1.json"],
        cwd=REPO, capture_output=True, check=False,
    )  # fmt: skip
    if head.returncode != 0:
        pytest.skip("git history not available")
    assert hashlib.sha256(head.stdout).hexdigest() == hashlib.sha256(V1_FILE.read_bytes()).hexdigest()
