"""Versioned session calendar, at-the-door source-date validation, and the corrected lake.

Synthetic raw files use the real modern Bhavcopy layout (DATE1, PREV_CLOSE,
CLOSE_PRICE). The scenario mirrors the 2026 evidence (docs/architecture/
nse-trading-calendar-validation.md): NSE serves the previous session's file for a
holiday request, so a file's OWN date is the only trustworthy session stamp.
"""

from datetime import date, datetime, timedelta
import hashlib
import json
from pathlib import Path

import pandas as pd
import pytest

from qe.data.panel import load_panel, resolve_panel_files
from qe.data.session_calendar import (
    CalendarError,
    CalendarUnknown,
    SessionCalendar,
    SessionInfo,
    load_calendar,
    read_calendar,
    save_calendar,
)
from qe.data.session_ingest import (
    build_corrected_lake,
    compute_continuity,
    derive_calendar,
    read_source_dates,
    scan_raw,
    validate_source,
)
from qe.data.snapshot import load_manifest, verify_snapshot
from qe.engine.sim import month_end_positions

REPO = Path(__file__).resolve().parents[2]
SYMS = {"AAA": 100.0, "BBB": 250.0, "CCC": 40.0, "DDD": 1000.0}
HEADER = (
    "SYMBOL, SERIES, DATE1, PREV_CLOSE, OPEN_PRICE, HIGH_PRICE, LOW_PRICE, LAST_PRICE, "
    "CLOSE_PRICE, AVG_PRICE, TTL_TRD_QNTY, TURNOVER_LACS, NO_OF_TRADES, DELIV_QTY, DELIV_PER"
)


def d(s: str) -> date:
    return date.fromisoformat(s)


def csv_bytes(source: date, prev_factor: float, factor: float) -> bytes:
    """One synthetic NSE file: every symbol's close is base * factor."""
    rows = [HEADER]
    for sym, base in SYMS.items():
        c, p = round(base * factor, 2), round(base * prev_factor, 2)
        rows.append(
            f"{sym}, EQ, {source.strftime('%d-%b-%Y')}, {p}, {c}, {c + 1}, {c - 1}, {c}, {c}, {c}, "
            f"1000, 10.0, 50, 500, 50.0"
        )
    rows.append(f"ZZZ, BE, {source.strftime('%d-%b-%Y')}, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1.0")
    return ("\n".join(rows) + "\n").encode()


# requested date -> (source date, prev factor, factor). Mirrors the 2026 pattern.
SCENARIO: dict[str, tuple[str, float, float]] = {
    "2026-03-25": ("2026-03-25", 0.99, 1.00),
    "2026-03-26": ("2026-03-25", 0.99, 1.00),  # holiday: NSE serves Wed's file
    "2026-03-27": ("2026-03-27", 1.00, 1.01),
    "2026-03-30": ("2026-03-30", 1.01, 1.02),  # real last session of March
    "2026-03-31": ("2026-03-30", 1.01, 1.02),  # holiday + fake month-end
    "2026-04-01": ("2026-04-01", 1.02, 1.03),
    "2026-04-02": ("2026-04-02", 1.03, 1.04),
    # 2026-04-03 Fri: no file at all (a clean 404 holiday)
    "2026-04-04": ("2026-04-04", 1.04, 1.05),  # Saturday special session, self-dated
    "2026-04-06": ("2026-04-06", 1.05, 1.06),
    # 2026-04-07 Tue: a real session whose download is missing (a failed download)
    "2026-04-08": ("2026-04-08", 1.07, 1.08),  # PREV_CLOSE 1.07 != 04-06's 1.06
    "2026-04-09": ("2026-04-09", 1.08, 1.09),
    "2026-04-10": ("2026-04-10", 1.09, 1.10),
    # Sat 04-11 / Sun 04-12: no files; Monday's PREV_CLOSE says something traded
    "2026-04-13": ("2026-04-13", 1.11, 1.12),
    "2026-04-14": ("2026-01-08", 1.0, 1.0),  # far-stale: 96 days old
}


def write_raw(root: Path, scenario: dict[str, tuple[str, float, float]] = SCENARIO) -> Path:
    raw = root / "raw"
    ing = raw / "ingest_date=2026-10-01"
    ing.mkdir(parents=True)
    for req, (src, pf, f) in scenario.items():
        (ing / f"sec_bhavdata_full_{d(req).strftime('%d%m%Y')}.csv").write_bytes(
            csv_bytes(d(src), pf, f)
        )
    return raw


def derive(raw: Path, version: str = "t1", start: str = "2026-03-25", end: str = "2026-04-14"):
    files = scan_raw(raw, d(start), d(end))
    return files, derive_calendar(
        files, compute_continuity(raw, files), version=version, coverage_start=d(start)
    )


def parse_fn(raw: bytes, day: date) -> pd.DataFrame:
    df = pd.read_csv(pd.io.common.BytesIO(raw), skipinitialspace=True)
    df = df[df["SERIES"].str.strip() == "EQ"].copy()
    ts = pd.Timestamp(day.isoformat() + " 15:30:00").tz_localize("Asia/Kolkata")
    return pd.DataFrame(
        {
            "symbol": df["SYMBOL"].str.strip().to_numpy(),
            "timestamp": ts,
            "open": df["OPEN_PRICE"].to_numpy(),
            "high": df["HIGH_PRICE"].to_numpy(),
            "low": df["LOW_PRICE"].to_numpy(),
            "close": df["CLOSE_PRICE"].to_numpy(),
            "volume": df["TTL_TRD_QNTY"].astype("int64").to_numpy(),
            "delivery_pct": df["DELIV_PER"].to_numpy(),
            "market": "NSE",
            "segment": "EQ",
            "interval": "1d",
            "source": "bhavcopy",
            "trust_level": "HIGH",
        }
    )


SCHEMA_COLS = [
    "timestamp", "symbol", "market", "segment", "interval", "open", "high", "low", "close",
    "volume", "delivery_pct", "source", "trust_level",
]  # fmt: skip


@pytest.fixture()
def world(tmp_path):
    raw = write_raw(tmp_path)
    files, cal = derive(raw)
    return tmp_path, raw, files, cal


def build(world_, out_name: str, cal=None, validated_at: str = "2026-10-01T16:00:00+00:00"):
    tmp, raw, files, c = world_
    return build_corrected_lake(
        raw, files, cal or c, tmp / out_name,
        parse_fn=parse_fn, schema_cols=SCHEMA_COLS, validated_at=validated_at,
    )  # fmt: skip


# --- source dates and the at-the-door gate ---------------------------------------


def test_the_files_own_date_is_read_not_the_filename(world):
    _, _, files, _ = world
    stale = files[d("2026-03-31")]
    assert stale.source_dates == (d("2026-03-30"),)  # the file for 03-31 says 03-30
    assert files[d("2026-03-30")].source_dates == (d("2026-03-30"),)


def test_stale_holiday_file_is_quarantined_not_a_session(world):
    _, _, files, cal = world
    for req in ("2026-03-26", "2026-03-31"):
        v = validate_source(d(req), files[d(req)].source_dates, cal)
        assert not v.accepted and v.reason_code == "SOURCE_DATE_STALE"


def test_far_stale_source_is_rejected_with_its_own_reason(world):
    _, _, files, cal = world
    v = validate_source(d("2026-04-14"), files[d("2026-04-14")].source_dates, cal)
    assert (v.accepted, v.reason_code) == (False, "SOURCE_DATE_FAR_STALE")
    assert "96 days" in v.detail


def test_future_dated_and_ambiguous_sources_are_rejected(world):
    _, _, _, cal = world
    assert validate_source(d("2026-03-27"), (d("2026-03-30"),), cal).reason_code == "SOURCE_DATE_FUTURE"
    assert validate_source(d("2026-03-27"), (), cal).reason_code == "SOURCE_DATE_MISSING_OR_AMBIGUOUS"
    two = (d("2026-03-26"), d("2026-03-27"))
    assert validate_source(d("2026-03-27"), two, cal).reason_code == "SOURCE_DATE_MISSING_OR_AMBIGUOUS"


def test_ordinary_trading_day_is_accepted(world):
    _, _, files, cal = world
    v = validate_source(d("2026-04-01"), files[d("2026-04-01")].source_dates, cal)
    assert v.accepted and v.reason_code == "ACCEPTED"


def test_a_calendar_that_does_not_know_the_date_rejects_even_a_self_dated_file(world):
    _, _, _, cal = world
    # self-dated and fine at the door, but the calendar has no confirmed answer for 2026-04-07
    v = validate_source(d("2026-04-07"), (d("2026-04-07"),), cal)
    assert (v.accepted, v.reason_code) == (False, "CALENDAR_UNKNOWN")
    v = validate_source(d("2026-04-11"), (d("2026-04-11"),), cal)
    assert (v.accepted, v.reason_code) == (False, "CALENDAR_UNVERIFIED")
    v = validate_source(d("2030-01-01"), (d("2030-01-01"),), cal)
    assert (v.accepted, v.reason_code) == (False, "CALENDAR_UNKNOWN")  # outside coverage


def test_self_dated_file_on_a_confirmed_holiday_is_rejected(world):
    _, _, _, cal = world
    v = validate_source(d("2026-03-26"), (d("2026-03-26"),), cal)
    assert (v.accepted, v.reason_code) == (False, "CALENDAR_NOT_A_SESSION")


# --- the derived calendar ----------------------------------------------------------


def test_calendar_classification(world):
    _, _, _, cal = world
    for day in ("2026-03-26", "2026-03-31"):  # stale-file holidays
        i = cal.session_info(d(day))
        assert (i.status, i.is_session, i.session_type) == ("CONFIRMED", False, "HOLIDAY")
        assert i.reason_code == "HOLIDAY_STALE_FILE_CONTINUITY"
    i = cal.session_info(d("2026-04-03"))  # a clean 404 holiday, settled by continuity
    assert (i.status, i.is_session, i.reason_code) == ("CONFIRMED", False, "HOLIDAY_NO_FILE_CONTINUITY")
    i = cal.session_info(d("2026-03-28"))  # an ordinary weekend
    assert (i.status, i.is_session, i.reason_code) == ("CONFIRMED", False, "WEEKEND_NO_SESSION_CONTINUITY")
    i = cal.session_info(d("2026-04-07"))  # missing download inside a continuity break
    assert (i.status, i.is_session) == ("UNKNOWN", False)
    for day in ("2026-04-11", "2026-04-12"):  # possible weekend session: not settled
        assert cal.session_info(d(day)).status == "UNVERIFIED"
    for day in ("2026-03-25", "2026-03-30", "2026-04-01"):
        assert cal.session_info(d(day)).is_session


def test_a_weekend_session_is_representable_and_valid(world):
    _, _, files, cal = world
    sat = d("2026-04-04")
    assert sat.weekday() == 5
    i = cal.session_info(sat)
    assert (i.is_session, i.session_type, i.status) == (True, "SPECIAL", "CONFIRMED")
    assert validate_source(sat, files[sat].source_dates, cal).accepted
    assert sat in cal.sessions_between(d("2026-04-02"), d("2026-04-06"))


def test_unverified_and_unknown_fail_closed_never_guess(world):
    _, _, _, cal = world
    for day in ("2026-04-11", "2026-04-07", "2027-01-04"):
        with pytest.raises(CalendarUnknown):
            cal.is_session(d(day))
    with pytest.raises(CalendarUnknown):
        cal.sessions_between(d("2026-04-06"), d("2026-04-08"))  # touches 04-07
    # diagnostics-only escape hatch ignores unsettled dates, and says so by name
    assert cal.sessions_between(d("2026-04-06"), d("2026-04-08"), strict=False) == [
        d("2026-04-06"),
        d("2026-04-08"),
    ]


def test_sessions_counted_for_staleness_semantics(world):
    _, _, _, cal = world
    # holidays and weekends are not sessions; the special Saturday session is
    assert cal.sessions_after(d("2026-03-25"), d("2026-03-27")) == 1  # 03-26 holiday
    assert cal.sessions_after(d("2026-03-27"), d("2026-03-30")) == 1  # weekend
    assert cal.sessions_after(d("2026-03-30"), d("2026-04-01")) == 1  # 03-31 holiday
    assert cal.sessions_after(d("2026-04-02"), d("2026-04-06")) == 2  # Sat special + Mon
    assert cal.sessions_after(d("2026-04-06"), d("2026-04-06")) == 0
    with pytest.raises(CalendarUnknown):  # an unsettled date inside the window
        cal.sessions_after(d("2026-04-06"), d("2026-04-09"))


def test_consecutive_sessions_with_identical_prices_are_both_valid(tmp_path):
    same = {
        "2026-05-04": ("2026-05-04", 1.0, 1.0),
        "2026-05-05": ("2026-05-05", 1.0, 1.0),  # same closes as the day before, different date
        "2026-05-06": ("2026-05-06", 1.0, 1.0),
    }
    raw = write_raw(tmp_path, same)
    files, cal = derive(raw, start="2026-05-04", end="2026-05-06")
    assert [validate_source(x, files[x].source_dates, cal).accepted for x in sorted(files)] == [
        True,
        True,
        True,
    ]
    assert cal.sessions_between(d("2026-05-04"), d("2026-05-06")) == sorted(files)


def test_duplicate_raw_copies_must_be_identical(tmp_path):
    raw = write_raw(tmp_path, {"2026-05-04": ("2026-05-04", 1.0, 1.0)})
    other = raw / "ingest_date=2026-10-02"
    other.mkdir()
    name = "sec_bhavdata_full_04052026.csv"
    (other / name).write_bytes((raw / "ingest_date=2026-10-01" / name).read_bytes())
    ref = scan_raw(raw, d("2026-05-04"), d("2026-05-04"))[d("2026-05-04")]
    assert ref.also_at == (f"ingest_date=2026-10-02/{name}",)  # one session, both copies recorded
    (other / name).write_bytes(csv_bytes(d("2026-05-04"), 1.0, 2.0))
    with pytest.raises(CalendarError, match="different content"):
        scan_raw(raw, d("2026-05-04"), d("2026-05-04"))


def test_xlsx_saved_as_csv_still_yields_its_internal_date(tmp_path):
    import io

    df = pd.read_csv(pd.io.common.BytesIO(csv_bytes(d("2026-05-04"), 1.0, 1.0)), skipinitialspace=True)
    buf = io.BytesIO()
    df.to_excel(buf, index=False)
    assert read_source_dates(buf.getvalue()) == (d("2026-05-04"),)


# --- calendar versioning and integrity ----------------------------------------------


def test_calendar_roundtrip_digest_and_immutability(world, tmp_path):
    _, _, _, cal = world
    path = save_calendar(cal, tmp_path / "repo")
    back = read_calendar(path)
    assert back.digest == cal.digest and back.version == cal.version
    with pytest.raises(FileExistsError):  # a version is written once
        save_calendar(cal, tmp_path / "repo")
    raw = json.loads(path.read_text())
    raw["entries"][0]["is_session"] = not raw["entries"][0]["is_session"]
    with pytest.raises(CalendarError):  # the digest catches an edit (or an invalid entry)
        SessionCalendar.from_json(raw)
    raw = json.loads(path.read_text())
    raw["entries"][5]["reason_code"] = "EDITED"
    with pytest.raises(CalendarError, match="digest mismatch"):
        SessionCalendar.from_json(raw)


def test_a_different_version_has_a_different_digest(world):
    _, raw, _, cal = world
    _, cal2 = derive(raw, version="t2")
    assert cal2.version != cal.version and cal2.digest != cal.digest
    assert [e.reason_code for e in cal2.entries()] == [e.reason_code for e in cal.entries()]


def test_session_info_rejects_invalid_combinations():
    with pytest.raises(CalendarError):  # a session must be confirmed and not a HOLIDAY
        SessionInfo(d("2026-01-02"), True, "HOLIDAY", d("2026-01-02"), "x", "x", "t", "CONFIRMED", "x")
    with pytest.raises(CalendarError):
        SessionInfo(d("2026-01-02"), True, "REGULAR", d("2026-01-02"), "x", "x", "t", "UNVERIFIED", "x")


# --- the corrected lake ---------------------------------------------------------------


def test_only_accepted_files_reach_the_corrected_lake(world):
    res = build(world, "lake_v2")
    assert [x.isoformat() for x in sorted(res.sessions)] == [
        "2026-03-25", "2026-03-27", "2026-03-30", "2026-04-01", "2026-04-02",
        "2026-04-04", "2026-04-06", "2026-04-08", "2026-04-09", "2026-04-10", "2026-04-13",
    ]  # fmt: skip
    q = {x["requested_date"]: x["reason_code"] for x in res.quarantined}
    assert q == {
        "2026-03-26": "SOURCE_DATE_STALE",
        "2026-03-31": "SOURCE_DATE_STALE",
        "2026-04-14": "SOURCE_DATE_FAR_STALE",
    }
    tmp = world[0]
    files = resolve_panel_files(tmp / "lake_v2", d("2026-03-01"), d("2026-04-30"))
    panel = load_panel(files, d("2026-03-01"), d("2026-04-30"))
    days = [x.date().isoformat() for x in panel.close.index]
    assert "2026-03-26" not in days and "2026-03-31" not in days and "2026-04-14" not in days
    assert len(days) == len(res.sessions)


def test_quarantine_record_preserves_provenance(world):
    res = build(world, "lake_v2")
    rec = next(x for x in res.quarantined if x["requested_date"] == "2026-03-31")
    tmp, raw, files, cal = world
    assert rec["source_dates"] == ["2026-03-30"]
    assert rec["source_file"] == files[d("2026-03-31")].path
    assert rec["source_sha256"] == hashlib.sha256((raw / rec["source_file"]).read_bytes()).hexdigest()
    assert rec["size_bytes"] == (raw / rec["source_file"]).stat().st_size
    assert rec["calendar_version"] == "t1" and rec["calendar_digest"] == cal.digest
    assert rec["validation_timestamp"] == "2026-10-01T16:00:00+00:00"
    assert (raw / rec["source_file"]).exists()  # the raw source is never touched
    ledger = (tmp / "lake_v2" / "_calendar" / "quarantine.jsonl").read_text().splitlines()
    assert json.loads(ledger[0])["reason_code"].startswith("SOURCE_DATE")


def test_corrected_build_is_reproducible_and_calendar_version_is_in_the_snapshot_id(world):
    a = build(world, "lake_a")
    b = build(world, "lake_b")
    assert a.snapshot_id == b.snapshot_id  # same raw + same calendar + same timestamp
    c = build(world, "lake_c", validated_at="2026-10-02T00:00:00+00:00")
    assert c.snapshot_id != a.snapshot_id  # the quarantine ledger is a snapshot input
    _, raw, _, _ = world
    _, cal2 = derive(raw, version="t2")
    other = build(world, "lake_d", cal=cal2)
    assert other.snapshot_id != a.snapshot_id  # calendar version participates in identity
    assert other.calendar_version == "t2"
    tmp = world[0]
    assert verify_snapshot(tmp / "lake_a", load_manifest(tmp / "lake_a", a.snapshot_id)) == []


def test_build_never_overwrites_and_leaves_existing_data_untouched(world):
    tmp, raw, _, _ = world
    existing = tmp / "lake"
    (existing / "_snapshots").mkdir(parents=True)
    old_manifest = existing / "_snapshots" / "ds-0123456789abcdef.json"
    old_manifest.write_text('{"snapshot_id": "ds-0123456789abcdef"}')
    old_file = existing / "ohlcv" / "x.parquet"
    old_file.parent.mkdir(parents=True)
    old_file.write_bytes(b"existing lake bytes")
    raw_before = {p: p.read_bytes() for p in raw.rglob("*.csv")}
    snap = {p: hashlib.sha256(p.read_bytes()).hexdigest() for p in existing.rglob("*") if p.is_file()}

    build(world, "lake_v2")

    assert {p: hashlib.sha256(p.read_bytes()).hexdigest() for p in existing.rglob("*") if p.is_file()} == snap
    assert {p: p.read_bytes() for p in raw.rglob("*.csv")} == raw_before
    with pytest.raises(CalendarError, match="refusing to overwrite"):
        build(world, "lake_v2")  # a second build into the same directory is refused


# --- feature behaviour on the corrected data ------------------------------------------


def test_features_see_real_sessions_only(world):
    tmp = world[0]
    build(world, "lake_v2")
    files = resolve_panel_files(tmp / "lake_v2", d("2026-03-01"), d("2026-04-30"))
    panel = load_panel(files, d("2026-03-01"), d("2026-04-30"))
    rets = panel.close.pct_change().iloc[1:]
    # a holiday-as-session row would be an all-zero-return row; none may exist
    assert not (rets == 0).all(axis=1).any()
    # rolling windows count real sessions: 4 rows back from 04-06 is 03-30 (03-31 / 03-26 are not rows)
    idx = [x.date() for x in panel.close.index]
    assert idx[idx.index(d("2026-04-06")) - 4] == d("2026-03-30")
    # month-end handling: March's last session is the 30th, April starts on the 1st
    me = dict(month_end_positions(panel.index, d("2026-03-01")))
    assert d("2026-03-30") in me and d("2026-03-31") not in me
    assert d("2026-04-01") in idx and idx[idx.index(d("2026-03-30")) + 1] == d("2026-04-01")
    # a confirmed weekend special session is present, not dropped for being a weekend
    assert d("2026-04-04") in idx


def test_the_old_behaviour_would_have_kept_the_holiday(world):
    """Contrast: dating each file by its requested date (the old normaliser) keeps 03-31."""
    _, _, files, _ = world
    naive = sorted(files)  # every requested date with a file
    assert d("2026-03-31") in naive and d("2026-03-26") in naive


# --- the committed v1 calendar -----------------------------------------------------------

KNOWN_2026_STALE = [
    "2026-01-15", "2026-01-26", "2026-03-03", "2026-03-26", "2026-03-31", "2026-04-03",
    "2026-04-14", "2026-05-01", "2026-05-28", "2026-06-26", "2026-09-14",
]  # fmt: skip


@pytest.fixture(scope="module")
def v1() -> SessionCalendar:
    return load_calendar("v1", REPO)


@pytest.mark.parametrize("day", KNOWN_2026_STALE)
def test_v1_known_2026_stale_dates_are_confirmed_non_sessions(v1, day):
    i = v1.session_info(d(day))
    assert (i.status, i.is_session, i.session_type) == ("CONFIRMED", False, "HOLIDAY")
    # a stale file for that date (source = previous session) is rejected at the door
    prev = v1.session_info(d(day)).governing_session_date
    assert prev is not None and prev < d(day)
    assert not validate_source(d(day), (prev,), v1).accepted


def test_v1_2026_09_14_specifically(v1):
    i = v1.session_info(d("2026-09-14"))
    assert i.is_session is False and i.governing_session_date == d("2026-09-11")
    assert v1.session_info(d("2026-09-11")).is_session and v1.session_info(d("2026-09-15")).is_session


def test_v1_month_end_is_march_30_not_31(v1):
    assert v1.is_session(d("2026-03-30")) and not v1.is_session(d("2026-03-31"))
    assert v1.is_session(d("2026-04-01"))
    assert v1.sessions_between(d("2026-03-30"), d("2026-04-01")) == [d("2026-03-30"), d("2026-04-01")]


def test_v1_does_not_claim_the_2026_02_01_session(v1):
    i = v1.session_info(d("2026-02-01"))
    assert (i.status, i.is_session) == ("UNVERIFIED", False)
    with pytest.raises(CalendarUnknown):
        v1.is_session(d("2026-02-01"))


def test_v1_is_not_a_weekday_calendar(v1):
    # every one of the 11 weekday holidays is explicitly not a session...
    assert sum(1 for x in KNOWN_2026_STALE if not v1.is_session(d(x))) == 11
    # ...and the calendar says nothing (UNKNOWN) outside its coverage rather than guessing
    assert v1.session_info(d("2019-08-01")).status == "UNKNOWN"
    assert v1.session_info(d("2026-12-01")).status == "UNKNOWN"


def test_v1_provenance_states_its_limits(v1):
    assert v1.provenance["authoritative_nse_calendar_consulted"] is False
    assert "never decisive" in v1.provenance["bse_calendar"]
    assert v1.coverage == (date(2019, 8, 23), date(2026, 9, 30))
    assert datetime.fromisoformat("2026-09-30T00:00:00").date() == v1.coverage[1]
    assert v1.session_info(d("2026-09-30")).is_session


def test_v1_calendar_file_digest_verifies():
    # load_calendar re-checks the digest of the committed file
    assert load_calendar("v1", REPO).digest == read_calendar(
        REPO / "governance" / "calendars" / "nse-session-v1.json"
    ).digest


def test_weekdays_alone_never_define_a_session(v1):
    wk = [d("2026-01-01") + timedelta(days=i) for i in range(0, 273)]
    wk = [x for x in wk if x.weekday() < 5 and x <= date(2026, 9, 30)]
    non = [x for x in wk if v1.session_info(x).status == "CONFIRMED" and not v1.session_info(x).is_session]
    assert len(non) == 11  # exactly the holidays; the other 184 weekdays are confirmed sessions
    assert len(wk) - len(non) == 184
