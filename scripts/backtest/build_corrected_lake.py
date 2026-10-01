#!/usr/bin/env python3
"""Versioned NSE session calendar + corrected (calendar-validated) price lake.

Offline and read-only toward everything that exists: it reads the raw Bhavcopy
archive, never writes into ``backtest-data/lake`` or ``raw``, never overwrites a
calendar version, and refuses to write into a non-empty output directory.

    # 1. derive an immutable calendar version from raw evidence -> governance/calendars/
    python scripts/backtest/build_corrected_lake.py calendar --version v1 --coverage-start 2019-08-23

    # 2. build the corrected lake (own root, own snapshot) from raw + that calendar
    python scripts/backtest/build_corrected_lake.py lake --calendar-version v1 \
        --out backtest-data/lake_v2/nse-cal-v1

No network, no credentials, no LLM, no broker.
Design: docs/architecture/nse-trading-calendar-validation.md
"""

from __future__ import annotations

import argparse
from datetime import UTC, date, datetime
import importlib.util
from pathlib import Path
import sys

_REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_REPO))

from qe.data.session_calendar import load_calendar, save_calendar  # noqa: E402
from qe.data.session_ingest import (  # noqa: E402
    build_corrected_lake,
    compute_continuity,
    derive_calendar,
    scan_raw,
)

RAW_ROOT = _REPO / "backtest-data" / "raw" / "bhavcopy"


def _downloader():
    """The existing downloader's parser + schema, imported unmodified."""
    spec = importlib.util.spec_from_file_location(
        "download_bhavcopy", _REPO / "scripts" / "backtest" / "download_bhavcopy.py"
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _bse_sessions(start: date, end: date) -> tuple[set[date] | None, str]:
    """BSE (XBOM) sessions as a corroborating note. Optional; never decisive."""
    try:
        import exchange_calendars as xc
    except ImportError:
        return None, "exchange_calendars not installed"
    cal = xc.get_calendar("XBOM")
    sess = {d.date() for d in cal.sessions_in_range(start.isoformat(), end.isoformat())}
    return sess, f"exchange_calendars {xc.__version__} XBOM"


def cmd_calendar(args: argparse.Namespace) -> int:
    start, end = date.fromisoformat(args.coverage_start), date.fromisoformat(args.end)
    files = scan_raw(args.raw_root, start, end)
    print(f"raw files in [{start}, {end}]: {len(files)}")
    continuity = compute_continuity(args.raw_root, files)
    bse, bse_note = _bse_sessions(start, end)
    cal = derive_calendar(
        files,
        continuity,
        version=args.version,
        coverage_start=start,
        bse_sessions=bse,
        provenance={"bse_source": bse_note, "derived_on": args.derived_on},
    )
    path = save_calendar(cal, _REPO)  # refuses to overwrite an existing version
    from collections import Counter

    c = Counter((e.status, e.session_type, e.reason_code) for e in cal.entries())
    print(f"calendar {cal.version} digest {cal.digest}\n  coverage {cal.coverage[0]} .. {cal.coverage[1]}")
    for k, v in sorted(c.items()):
        print(f"  {v:5d}  {k}")
    print(f"written: {path}")
    return 0


def cmd_lake(args: argparse.Namespace) -> int:
    cal = load_calendar(args.calendar_version, _REPO)
    dl = _downloader()
    files = scan_raw(args.raw_root, cal.coverage[0], cal.coverage[1])
    out = Path(args.out)
    validated_at = args.validated_at or datetime.now(UTC).isoformat(timespec="seconds")
    res = build_corrected_lake(
        args.raw_root,
        files,
        cal,
        out,
        parse_fn=dl._parse_bhavcopy,
        schema_cols=[f.name for f in dl.PARQUET_SCHEMA],
        validated_at=validated_at,
    )
    print(f"corrected lake : {res.out_root}")
    print(f"snapshot       : {res.snapshot_id}")
    print(f"calendar       : {res.calendar_version} ({res.calendar_digest[:16]}…)")
    print(f"accepted files : {res.accepted_files}  quarantined: {len(res.quarantined)}")
    print(f"rows/symbols   : {res.rows} / {res.symbols}   parquet files: {res.parquet_files}")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("calendar", help="derive an immutable calendar version from raw evidence")
    c.add_argument("--version", required=True)
    c.add_argument("--coverage-start", required=True, help="first date to classify (YYYY-MM-DD)")
    c.add_argument("--end", default="2026-09-30", help="last date to classify")
    c.add_argument("--derived-on", default=date.today().isoformat())
    c.add_argument("--raw-root", default=str(RAW_ROOT))
    c.set_defaults(fn=cmd_calendar)
    lk = sub.add_parser("lake", help="build the corrected lake + snapshot into a NEW directory")
    lk.add_argument("--calendar-version", required=True)
    lk.add_argument("--out", required=True)
    lk.add_argument("--validated-at", default=None, help="fixed ISO timestamp (reproducible rebuilds)")
    lk.add_argument("--raw-root", default=str(RAW_ROOT))
    lk.set_defaults(fn=cmd_lake)
    args = ap.parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
