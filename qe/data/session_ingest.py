"""Session-aware Bhavcopy ingest: at-the-door validation and the corrected lake.

Why this exists (docs/architecture/nse-trading-calendar-validation.md): for a
market holiday the modern NSE archive does not 404 — it serves the PREVIOUS
session's file, and the old normaliser stamped it with the requested date, so
the holiday became a "trading session". Two controls fix that without touching
the existing lake:

  1. SOURCE DATE (``validate_source``): a file's own date column (DATE1) must
     equal the date that was requested. A mismatch is quarantined: no lake row,
     provenance kept. Content similarity is never the rule — two real sessions
     may close at the same prices; two real sessions never carry the same date.
  2. CALENDAR: the requested date must be a CONFIRMED session in a versioned
     ``SessionCalendar``. UNVERIFIED / UNKNOWN dates fail closed.

The calendar itself is derived from raw evidence (``derive_calendar``): a file
that carries its own date is a session; the dates between two consecutive
sessions are non-sessions only if the later session's PREV_CLOSE equals the
earlier session's CLOSE (nothing traded in between). Anything not settled stays
UNVERIFIED/UNKNOWN. The BSE calendar is recorded as a corroborating note only.

The corrected lake is a NEW root (``lake_v2/...``); nothing existing is edited.
"""

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
import hashlib
import io
from itertools import pairwise
import json
from pathlib import Path
import re
from typing import Any

import pandas as pd

from qe.data.session_calendar import (
    CalendarError,
    SessionCalendar,
    SessionInfo,
)
from qe.data.snapshot import create_snapshot

CONTINUITY_THRESHOLD = 0.9  # share of symbols whose PREV_CLOSE == previous session CLOSE
FAR_STALE_DAYS = 7  # a source older than this is reported as FAR_STALE (diagnostic split)
_RAW_NAME = re.compile(r"^sec_bhavdata_full_(\d{8})\.csv$")

# --- source files ------------------------------------------------------------


@dataclass(frozen=True)
class RawRef:
    requested_date: date
    path: str  # relative to the raw root
    sha256: str
    size_bytes: int
    source_dates: tuple[date, ...]
    also_at: tuple[str, ...] = ()  # byte-identical copies under other ingest directories


def _parse_day(v: Any) -> date:
    if isinstance(v, (pd.Timestamp, datetime)):
        return v.date()
    s = str(v).strip()
    try:
        return datetime.strptime(s.title(), "%d-%b-%Y").date()
    except ValueError:
        return pd.to_datetime(s, dayfirst=True).date()


def _read_table(raw: bytes) -> pd.DataFrame:
    if raw[:2] == b"PK":  # an XLSX saved with a .csv name (2022-08-08)
        df = pd.read_excel(io.BytesIO(raw))
    else:
        df = pd.read_csv(io.BytesIO(raw), skipinitialspace=True)
    df.columns = [str(c).strip() for c in df.columns]
    return df


def read_source_dates(raw: bytes) -> tuple[date, ...]:
    """Every distinct date the file itself declares (DATE1, or TIMESTAMP in the
    legacy format), sorted. A healthy file has exactly one."""
    df = _read_table(raw)
    col = "DATE1" if "DATE1" in df.columns else ("TIMESTAMP" if "TIMESTAMP" in df.columns else None)
    if col is None:
        return ()
    return tuple(sorted({_parse_day(v) for v in df[col].dropna().unique()}))


def scan_raw(raw_root: str | Path, start: date, end: date) -> dict[date, RawRef]:
    """Index the modern raw files whose REQUESTED date is in [start, end].

    The same requested date under several ingest directories must be byte-identical
    (it is kept once, the copies recorded); differing copies are an error."""
    raw_root = Path(raw_root)
    found: dict[date, list[Path]] = {}
    for p in sorted(raw_root.glob("ingest_date=*/sec_bhavdata_full_*.csv")):
        m = _RAW_NAME.match(p.name)
        if not m:
            continue
        d = datetime.strptime(m.group(1), "%d%m%Y").date()
        if start <= d <= end:
            found.setdefault(d, []).append(p)
    out: dict[date, RawRef] = {}
    for d, paths in sorted(found.items()):
        data = [(p, p.read_bytes()) for p in paths]
        hashes = {hashlib.sha256(b).hexdigest() for _, b in data}
        if len(hashes) != 1:
            raise CalendarError(f"{d}: {len(paths)} raw copies with different content: {paths}")
        p0, b0 = data[0]
        out[d] = RawRef(
            requested_date=d,
            path=str(p0.relative_to(raw_root)),
            sha256=hashes.pop(),
            size_bytes=len(b0),
            source_dates=read_source_dates(b0),
            also_at=tuple(str(p.relative_to(raw_root)) for p, _ in data[1:]),
        )
    return out


# --- at-the-door validation ---------------------------------------------------


@dataclass(frozen=True)
class Verdict:
    accepted: bool
    reason_code: str  # ACCEPTED or a quarantine reason
    detail: str = ""


def validate_source(
    requested: date, source_dates: tuple[date, ...], calendar: SessionCalendar
) -> Verdict:
    """The two gates, in order. Only a file that passes both reaches the lake."""
    if len(source_dates) != 1:
        return Verdict(False, "SOURCE_DATE_MISSING_OR_AMBIGUOUS", f"source dates: {list(source_dates)}")
    source = source_dates[0]
    if source != requested:
        lag = (requested - source).days
        if lag < 0:
            return Verdict(False, "SOURCE_DATE_FUTURE", f"source {source} is after requested {requested}")
        code = "SOURCE_DATE_FAR_STALE" if lag > FAR_STALE_DAYS else "SOURCE_DATE_STALE"
        return Verdict(False, code, f"requested {requested} but the file is dated {source} ({lag} days)")
    info = calendar.session_info(requested)
    if info.status != "CONFIRMED":
        return Verdict(
            False, f"CALENDAR_{info.status}", f"{requested}: {info.reason_code} in {calendar.version}"
        )
    if not info.is_session:
        return Verdict(False, "CALENDAR_NOT_A_SESSION", f"{requested}: {info.reason_code}")
    return Verdict(True, "ACCEPTED")


# --- calendar derivation ---------------------------------------------------------


def eq_close_prev(raw: bytes) -> pd.DataFrame:
    """EQ-series close and reported previous close per symbol (modern or legacy columns)."""
    df = _read_table(raw)
    close = "CLOSE_PRICE" if "CLOSE_PRICE" in df.columns else "CLOSE"
    prev = "PREV_CLOSE" if "PREV_CLOSE" in df.columns else "PREVCLOSE"
    df = df[df["SERIES"].astype(str).str.strip() == "EQ"].copy()
    df["SYMBOL"] = df["SYMBOL"].astype(str).str.strip()
    out = df.set_index("SYMBOL")[[close, prev]].astype(float).round(2)
    out.columns = ["close", "prev"]
    return out


def prev_close_continuity(prev_session_raw: bytes, session_raw: bytes) -> float:
    """Share of symbols whose reported previous close equals the earlier session's close.
    ~1.0 means nothing traded in between; a value near 0 means a session is missing."""
    a, b = eq_close_prev(prev_session_raw), eq_close_prev(session_raw)
    idx = a.index.intersection(b.index)
    if len(idx) == 0:
        return 0.0
    return float((b.loc[idx, "prev"] == a.loc[idx, "close"]).mean())


def compute_continuity(raw_root: str | Path, files: dict[date, RawRef]) -> dict[date, float]:
    """For every self-dated session B, continuity against the previous self-dated session."""
    raw_root = Path(raw_root)
    sessions = sorted(d for d, r in files.items() if r.source_dates == (d,))
    out: dict[date, float] = {}
    prev_bytes: bytes | None = None
    for d in sessions:
        cur = (raw_root / files[d].path).read_bytes()
        if prev_bytes is not None:
            out[d] = prev_close_continuity(prev_bytes, cur)
        prev_bytes = cur
    return out


def _bse_note(d: date, bse: set[date] | None, is_session: bool) -> str:
    if bse is None:
        return "bse_xc=n/a"
    return "bse_xc=agree" if (d in bse) == is_session else "bse_xc=DISAGREE"


def derive_calendar(
    files: dict[date, RawRef],
    continuity: dict[date, float],
    *,
    version: str,
    coverage_start: date,
    bse_sessions: set[date] | None = None,
    threshold: float = CONTINUITY_THRESHOLD,
    provenance: dict[str, Any] | None = None,
) -> SessionCalendar:
    """Classify every calendar date between the first and last self-dated session.

    session           the file for that date carries that date (NSE's own stamp)
    HOLIDAY/CONFIRMED between two sessions whose PREV_CLOSE/CLOSE continuity holds
    UNVERIFIED        a weekend date inside a continuity break (possible special session)
    UNKNOWN           a weekday inside a continuity break (failed download, or a holiday)
    """
    sessions = sorted(d for d, r in files.items() if r.source_dates == (d,) and d >= coverage_start)
    if not sessions:
        raise CalendarError("no self-dated session in the raw archive; cannot derive a calendar")
    # stale files that carry an earlier session of a (weekend) date we may be missing
    served_by: dict[date, list[date]] = {}
    for d, r in files.items():
        if len(r.source_dates) == 1 and r.source_dates[0] != d:
            served_by.setdefault(r.source_dates[0], []).append(d)

    entries: dict[date, SessionInfo] = {}

    def ref(d: date) -> str:
        r = files.get(d)
        return f"{r.path}#sha256={r.sha256[:16]}" if r else "no raw file"

    for d in sessions:
        weekend = d.weekday() >= 5
        entries[d] = SessionInfo(
            calendar_date=d,
            is_session=True,
            session_type="SPECIAL" if weekend else "REGULAR",
            governing_session_date=d,
            source="nse_file_stamp",
            source_reference=f"{ref(d)}; {_bse_note(d, bse_sessions, True)}",
            calendar_version=version,
            status="CONFIRMED",
            reason_code="NSE_FILE_SELF_DATED",
        )

    for a, b in pairwise(sessions):
        c = continuity.get(b)
        settled = c is not None and c >= threshold
        d = a + timedelta(days=1)
        while d < b:
            weekend = d.weekday() >= 5
            stale = files.get(d)
            if settled:
                if weekend:
                    reason = "WEEKEND_NO_SESSION_CONTINUITY"
                elif stale is not None:
                    reason = "HOLIDAY_STALE_FILE_CONTINUITY"
                else:
                    reason = "HOLIDAY_NO_FILE_CONTINUITY"
                entries[d] = SessionInfo(
                    d, False, "HOLIDAY", a, "nse_file_stamp+prev_close_continuity",
                    f"{ref(d)}; continuity({a}->{b})={c:.4f}; {_bse_note(d, bse_sessions, False)}",
                    version, "CONFIRMED", reason,
                )  # fmt: skip
            else:
                note = f"continuity({a}->{b})=" + ("none" if c is None else f"{c:.4f}")
                if weekend and d in served_by:
                    status, reason = "UNVERIFIED", "SPECIAL_SESSION_EVIDENCE_IN_QUARANTINE"
                    note += f"; a file requested for {sorted(served_by[d])} carries this date"
                elif weekend:
                    status, reason = "UNVERIFIED", "CONTINUITY_BREAK_WEEKEND"
                elif stale is not None:
                    status, reason = "UNKNOWN", "CONTINUITY_BREAK_STALE_FILE"
                else:
                    status, reason = "UNKNOWN", "CONTINUITY_BREAK_NO_FILE"
                entries[d] = SessionInfo(
                    d, False, "HOLIDAY", None, "nse_file_stamp", f"{ref(d)}; {note}",
                    version, status, reason,
                )  # fmt: skip
            d += timedelta(days=1)

    prov = {
        "method": "NSE file self-date + PREV_CLOSE/CLOSE continuity between consecutive sessions",
        "continuity_threshold": threshold,
        "authoritative_nse_calendar_consulted": False,
        "bse_calendar": "corroborating note only (exchange_calendars XBOM); never decisive",
        "raw_files": len(files),
        "raw_archive_digest": hashlib.sha256(
            "\n".join(f"{d.isoformat()}:{files[d].sha256}" for d in sorted(files)).encode()
        ).hexdigest(),
        **(provenance or {}),
    }
    return SessionCalendar(version, (sessions[0], sessions[-1]), entries.values(), prov)


# --- corrected lake ---------------------------------------------------------------

SCHEMA_STRING_COLS = ["symbol", "isin", "market", "segment", "interval", "source", "trust_level"]


@dataclass
class BuildResult:
    out_root: Path
    snapshot_id: str
    calendar_version: str
    calendar_digest: str
    accepted_files: int = 0
    quarantined: list[dict[str, Any]] = field(default_factory=list)
    rows: int = 0
    symbols: int = 0
    sessions: list[date] = field(default_factory=list)
    parquet_files: int = 0


def build_corrected_lake(
    raw_root: str | Path,
    files: dict[date, RawRef],
    calendar: SessionCalendar,
    out_root: str | Path,
    *,
    parse_fn: Callable[[bytes, date], pd.DataFrame],
    schema_cols: list[str],
    validated_at: str,
    extra_scope: dict[str, Any] | None = None,
) -> BuildResult:
    """Validate every raw file against the source-date and calendar gates and write
    ONLY accepted files into a NEW lake root. Refuses to write into a non-empty root."""
    import pyarrow as pa
    import pyarrow.parquet as pq

    raw_root, out_root = Path(raw_root), Path(out_root)
    if out_root.exists() and any(out_root.iterdir()):
        raise CalendarError(f"{out_root} already exists and is not empty — refusing to overwrite")
    out_root.mkdir(parents=True, exist_ok=True)

    result = BuildResult(out_root, "", calendar.version, calendar.digest)
    accepted: dict[int, list[tuple[date, RawRef]]] = {}
    for d in sorted(files):
        r = files[d]
        v = validate_source(d, r.source_dates, calendar)
        if v.accepted:
            accepted.setdefault(d.year, []).append((d, r))
            result.accepted_files += 1
            result.sessions.append(d)
        else:
            result.quarantined.append(
                {
                    "requested_date": d.isoformat(),
                    "source_dates": [s.isoformat() for s in r.source_dates],
                    "source_file": r.path,
                    "source_sha256": r.sha256,
                    "size_bytes": r.size_bytes,
                    "reason_code": v.reason_code,
                    "detail": v.detail,
                    "calendar_version": calendar.version,
                    "calendar_digest": calendar.digest,
                    "validation_timestamp": validated_at,
                }
            )

    symbols: set[str] = set()
    written: list[Path] = []
    for year in sorted(accepted):
        frames: dict[str, list[pd.DataFrame]] = {}
        for d, r in accepted[year]:
            df = parse_fn((raw_root / r.path).read_bytes(), d)
            if df.empty:
                continue
            result.rows += len(df)
            for sym, grp in df.groupby("symbol"):
                frames.setdefault(sym, []).append(grp)
        for sym, parts in frames.items():
            combined = pd.concat(parts, ignore_index=True).sort_values("timestamp")
            for col in schema_cols:
                if col not in combined.columns:
                    combined[col] = None
            combined = combined[schema_cols]
            for col in SCHEMA_STRING_COLS:
                if col in combined.columns:
                    combined[col] = combined[col].astype(str).replace("None", None)
            table = pa.Table.from_pandas(combined, preserve_index=False)
            d_out = (
                out_root / "ohlcv" / "market=NSE" / "segment=EQ" / f"symbol={sym}"
                / "interval=1d" / f"year={year}"
            )  # fmt: skip
            d_out.mkdir(parents=True, exist_ok=True)
            p = d_out / "part-0.parquet"
            pq.write_table(table, p, compression="snappy")
            written.append(p)
            symbols.add(sym)
    result.symbols, result.parquet_files = len(symbols), len(written)

    cal_dir = out_root / "_calendar"
    cal_dir.mkdir()
    cal_file = cal_dir / f"nse-session-{calendar.version}.json"
    cal_file.write_text(json.dumps(calendar.to_json(), indent=1, sort_keys=True) + "\n")
    q_file = cal_dir / "quarantine.jsonl"
    q_file.write_text(
        "".join(json.dumps(q, sort_keys=True) + "\n" for q in result.quarantined)
    )
    # The calendar file and the quarantine ledger are snapshot inputs: calendar
    # version/digest and every quarantine decision participate in the snapshot id.
    scope = {
        "feed": "qe_corrected_lake",
        "market": "NSE",
        "segment": "EQ",
        "interval": "1d",
        "calendar_version": calendar.version,
        "calendar_digest": calendar.digest,
        "first_session": min(result.sessions).isoformat() if result.sessions else None,
        "last_session": max(result.sessions).isoformat() if result.sessions else None,
        "validated_at": validated_at,
        **(extra_scope or {}),
    }
    manifest = create_snapshot(out_root, [*sorted(written), cal_file, q_file], scope)
    result.snapshot_id = manifest["snapshot_id"]
    (cal_dir / "build_manifest.json").write_text(
        json.dumps(
            {
                "snapshot_id": result.snapshot_id,
                "calendar_version": calendar.version,
                "calendar_digest": calendar.digest,
                "accepted_files": result.accepted_files,
                "quarantined_files": len(result.quarantined),
                "rows": result.rows,
                "symbols": result.symbols,
                "validated_at": validated_at,
            },
            indent=1,
            sort_keys=True,
        )
        + "\n"
    )
    return result
