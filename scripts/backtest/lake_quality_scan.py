#!/usr/bin/env python3
"""Full local quality scan of the daily OHLCV lake roots (story E03-S1).

    python scripts/backtest/lake_quality_scan.py [--hydrate] [--roots legacy,corrected,us]
                                                 [--out-md FILE] [--out-json FILE]

Roots scanned (read-only):
    legacy     backtest-data/lake               market=NSE (segments EQ and INDICES)
    corrected  backtest-data/lake_v2/nse-cal-v1 market=NSE (segment EQ)
    us         backtest-data/lake               market=US  (segment EQ, Yahoo-sourced)

What is checked, per root:
    * the per-symbol suite in ``services/backtesting/data_quality.py`` (duplicates, invalid
      OHLC, non-positive prices, zero volume, missing trading days against a session list,
      outlier jumps, overnight gaps without a ledger entry, rows without an ISIN), run on
      every symbol and summed by check
    * lake-level checks the per-symbol suite cannot see:
        - non-session bars: weekend bars; for NSE, bars on dates calendar v1 marks as a
          CONFIRMED non-session, or as UNVERIFIED / UNKNOWN; for the US, bars on dates the
          NYSE calendar (exchange_calendars XNYS) says are closed
        - stale dates: a date on which most symbols repeat the previous bar exactly (open,
          high, low, close and volume), the signature of a holiday file stamped with the
          requested date (finding Q1 in docs/fmp/03)
        - missing sessions: dates the session list says were traded and on which the root
          has no bar for any symbol; and per-symbol holes between a symbol's first and last bar
        - ``prev_close`` continuity (NSE): the exchange's PREV_CLOSE against the close of the
          symbol's previous bar in the lake
        - coverage by year: symbols, rows and distinct dates
        - schema: timestamp time zone and time of day, column sets
    * corrected against legacy: dates and (symbol, date) rows present in one and not the
      other, and value differences on common rows
    * every snapshot manifest under the scanned lake roots is rehashed (qe.data.snapshot)

Session lists. NSE: calendar v1 (``governance/calendars/nse-session-v1.json``) is the only
authority inside its coverage (2019-08-23 … 2026-09-30); before that the scan uses the BSE
calendar from exchange_calendars (XBOM) as a corroborating reference only, and says so.
US: exchange_calendars XNYS. The scan never treats "Monday to Friday" as a session list.

Writes only the two report files. No network, no key, no lake file is changed. If iCloud has
evicted lake files the scan stops and lists them; --hydrate downloads exactly those first.
Needs pandas and pyarrow (the research interpreter).

Exit codes: 0 report written · 1 refused (missing input, evicted files without --hydrate).
"""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import UTC, date, datetime
import json
from pathlib import Path
import sys
from typing import Any

_REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_REPO / "services"))
sys.path.insert(1, str(_REPO))

from backtesting import eviction  # noqa: E402

DATA_ROOT = _REPO / "backtest-data"
CALENDAR_V1 = _REPO / "governance" / "calendars" / "nse-session-v1.json"
CA_LEDGER_V1 = _REPO / "governance" / "corporate_actions" / "nse-ca-v1.json"
EVIDENCE = _REPO / "docs" / "fmp" / "evidence"


@dataclass(frozen=True)
class RootSpec:
    key: str
    lake: str  # relative to the data root
    market: str
    tz: str
    label: str


ROOTS: dict[str, RootSpec] = {
    "legacy": RootSpec("legacy", "lake", "NSE", "Asia/Kolkata", "Legacy NSE lake (backtest-data/lake, market=NSE)"),
    "corrected": RootSpec("corrected", "lake_v2/nse-cal-v1", "NSE", "Asia/Kolkata",
                          "Corrected NSE lake (backtest-data/lake_v2/nse-cal-v1)"),
    "us": RootSpec("us", "lake", "US", "America/New_York", "US lake (backtest-data/lake, market=US, Yahoo)"),
}
READ_COLUMNS = ("timestamp", "symbol", "isin", "open", "high", "low", "close", "volume", "prev_close", "adj_close")
STALE_SHARE = 0.5  # a date is "stale" when more than half the symbols repeat their previous bar exactly
PREV_CLOSE_TOLERANCE = 0.005
MAX_EXAMPLES = 10


# ── reading ───────────────────────────────────────────────────────────────────
def lake_files(data_root: Path, spec: RootSpec, segment: str | None = None) -> list[Path]:
    base = data_root / spec.lake / "ohlcv" / f"market={spec.market}"
    pattern = f"{'segment=' + segment if segment else 'segment=*'}/symbol=*/interval=1d/year=*/part-*.parquet"
    return sorted(base.glob(pattern))


def read_root(data_root: Path, spec: RootSpec, *, segment: str | None = None, hydrate: bool = False,
              files: list[Path] | None = None) -> tuple[Any, dict[str, Any]]:
    """Every daily bar of one root as one DataFrame with a ``date`` column (exchange-local
    trading date) and a ``segment`` column. Also returns schema facts seen while reading."""
    import pandas as pd
    import pyarrow.parquet as pq

    files = lake_files(data_root, spec, segment) if files is None else files
    if not files:
        raise SystemExit(f"no Parquet files under {data_root / spec.lake}/ohlcv/market={spec.market}")
    eviction.require_local(files, download=hydrate, root=data_root, download_flag="--hydrate",
                           timeout_s=3600.0)
    frames, schemas, tzs = [], Counter(), Counter()
    for path in files:
        pf = pq.ParquetFile(path)
        names = pf.schema_arrow.names
        schemas[tuple(names)] += 1
        table = pf.read(columns=[c for c in READ_COLUMNS if c in names])
        tzs[str(table.schema.field("timestamp").type)] += 1
        df = table.to_pandas()
        df["segment"] = path.parts[-5].split("=", 1)[1]
        frames.append(df)
    df = pd.concat(frames, ignore_index=True)
    local = df["timestamp"].dt.tz_convert(spec.tz)
    df["date"] = local.dt.date
    df["tod"] = local.dt.strftime("%H:%M")
    for col in ("isin", "prev_close", "adj_close"):
        if col not in df.columns:
            df[col] = None
    facts = {"files": len(files), "column_sets": [{"columns": list(k), "files": v} for k, v in schemas.items()],
             "timestamp_types": dict(tzs), "time_of_day": dict(Counter(df["tod"]).most_common(5))}
    return df, facts


# ── session lists ─────────────────────────────────────────────────────────────
@dataclass
class NseCalendar:
    coverage: tuple[date, date]
    status: dict[date, tuple[str, bool, str]]  # date -> (status, is_session, reason_code)

    @classmethod
    def load(cls, path: Path = CALENDAR_V1) -> NseCalendar:
        raw = json.loads(path.read_text(encoding="utf-8"))
        cov = (date.fromisoformat(raw["coverage"][0]), date.fromisoformat(raw["coverage"][1]))
        status = {date.fromisoformat(e["calendar_date"]): (e["status"], bool(e["is_session"]), e["reason_code"])
                  for e in raw["entries"]}
        return cls(cov, status)

    def sessions(self) -> set[date]:
        return {d for d, (st, sess, _r) in self.status.items() if st == "CONFIRMED" and sess}

    def confirmed_closed(self) -> set[date]:
        return {d for d, (st, sess, _r) in self.status.items() if st == "CONFIRMED" and not sess}

    def uncertain(self) -> dict[date, str]:
        return {d: st for d, (st, _s, _r) in self.status.items() if st != "CONFIRMED"}


def exchange_sessions(code: str, start: date, end: date) -> set[date] | None:
    """Sessions from exchange_calendars (XNYS, XBOM), or None when the library is absent."""
    try:
        import exchange_calendars as xcals
    except ImportError:
        return None
    cal = xcals.get_calendar(code, start=min(start, date(2000, 1, 3)).isoformat())
    lo = max(start, cal.first_session.date())
    hi = min(end, cal.last_session.date())
    if lo > hi:
        return set()
    return {ts.date() for ts in cal.sessions_in_range(lo.isoformat(), hi.isoformat())}


def load_ledger_dates(path: Path = CA_LEDGER_V1) -> dict[str, set[date]]:
    raw = json.loads(path.read_text(encoding="utf-8"))
    out: dict[str, set[date]] = defaultdict(set)
    for e in raw["entries"]:
        out[e["symbol"]].add(date.fromisoformat(e["ex_date"]))
    return out


# ── checks ────────────────────────────────────────────────────────────────────
def per_symbol_suite(df: Any, *, segment_of: dict[str, str], calendar: list[date] | None,
                     ledger: dict[str, set[date]], source: str) -> dict[str, Any]:
    """data_quality.run_quality_checks on every symbol; issue counts summed by check."""
    from backtesting.data_quality import run_quality_checks
    from backtesting.s3_data_catalog import TrustLevel
    import pandas as pd

    # data_quality.py converts every timestamp to IST before taking its date. A US close at
    # 16:00 New York is the next calendar day in IST, so its date-based checks would shift
    # every US bar by a day. The suite is therefore given each bar re-stamped at 15:30 IST on
    # its own exchange-local trading date; nothing else about the bar changes.
    df = df.assign(timestamp=pd.to_datetime(df["date"]).dt.tz_localize("Asia/Kolkata")
                   + pd.Timedelta(hours=15, minutes=30))
    totals: Counter = Counter()
    symbols_hit: Counter = Counter()
    examples: dict[str, list[str]] = defaultdict(list)
    failed: list[str] = []
    now = datetime.now(UTC)
    for symbol, g in df.groupby("symbol", sort=True):
        seg = segment_of.get(symbol, "EQ")
        res = run_quality_checks(
            g, interval="1d", segment="INDEX" if seg == "INDICES" else "EQ", source=source,
            trust=TrustLevel.HIGH, symbol=symbol, calendar=calendar, corp_actions=ledger.get(symbol),
            now=now)
        if not res.passed:
            failed.append(symbol)
        for issue in res.issues:
            totals[issue.check] += issue.count
            symbols_hit[issue.check] += 1
            if len(examples[issue.check]) < MAX_EXAMPLES:
                examples[issue.check].append(f"{symbol}: {'; '.join(str(e) for e in issue.examples[:2])}")
    return {"rows_flagged_by_check": dict(sorted(totals.items())),
            "symbols_flagged_by_check": dict(sorted(symbols_hit.items())),
            "examples": dict(sorted(examples.items())),
            "symbols_with_an_error": len(failed), "error_symbols_examples": failed[:MAX_EXAMPLES]}


def non_session_bars(df: Any, *, market: str, cal: NseCalendar | None, us_sessions: set[date] | None,
                     bse_sessions: set[date] | None) -> dict[str, Any]:
    dates = df.groupby("date").size()
    weekend = {d: int(n) for d, n in dates.items() if d.weekday() >= 5}
    out: dict[str, Any] = {"weekend_dates": len(weekend), "weekend_rows": sum(weekend.values()),
                           "weekend_examples": [f"{d} ({n} rows)" for d, n in sorted(weekend.items())[:MAX_EXAMPLES]]}
    if market == "NSE" and cal is not None:
        closed, uncertain = cal.confirmed_closed(), cal.uncertain()
        lo, hi = cal.coverage
        on_closed = {d: int(n) for d, n in dates.items() if d in closed}
        on_uncertain = {d: int(n) for d, n in dates.items() if d in uncertain}
        out |= {
            "calendar_v1_confirmed_non_session_dates_with_bars": len(on_closed),
            "calendar_v1_confirmed_non_session_rows": sum(on_closed.values()),
            "calendar_v1_confirmed_non_session_examples": [
                f"{d} {cal.status[d][2]} ({n} rows)" for d, n in sorted(on_closed.items())[:MAX_EXAMPLES]],
            "calendar_v1_uncertain_dates_with_bars": len(on_uncertain),
            "calendar_v1_uncertain_rows": sum(on_uncertain.values()),
            "calendar_v1_uncertain_examples": [
                f"{d} {uncertain[d]} ({n} rows)" for d, n in sorted(on_uncertain.items())[:MAX_EXAMPLES]],
            "dates_before_calendar_coverage": int(sum(1 for d in dates.index if d < lo)),
            "dates_after_calendar_coverage": int(sum(1 for d in dates.index if d > hi)),
        }
        if bse_sessions is not None:
            pre = [d for d in dates.index if d < lo]
            not_bse = {d: int(dates[d]) for d in pre if d not in bse_sessions and d.weekday() < 5}
            out |= {"pre_coverage_weekday_dates_not_bse_sessions": len(not_bse),
                    "pre_coverage_not_bse_examples": [f"{d} ({n} rows)"
                                                      for d, n in sorted(not_bse.items())[:MAX_EXAMPLES]]}
    if market == "US" and us_sessions is not None:
        closed = {d: int(n) for d, n in dates.items() if d not in us_sessions}
        out |= {"xnys_closed_dates_with_bars": len(closed), "xnys_closed_rows": sum(closed.values()),
                "xnys_closed_examples": [f"{d} ({n} rows)" for d, n in sorted(closed.items())[:MAX_EXAMPLES]]}
    return out


def stale_dates(df: Any) -> dict[str, Any]:
    """Dates on which most symbols repeat their previous bar exactly."""
    cols = ["open", "high", "low", "close", "volume"]
    s = df.sort_values(["symbol", "date"])
    prev = s.groupby("symbol")[cols].shift(1)
    same = (s[cols].values == prev.values).all(axis=1)
    has_prev = prev["close"].notna().values
    frame = s.assign(_same=same & has_prev, _has=has_prev)
    per_date = frame.groupby("date").agg(same=("_same", "sum"), comparable=("_has", "sum"))
    per_date = per_date[per_date["comparable"] >= 20]
    per_date["share"] = per_date["same"] / per_date["comparable"]
    hits = per_date[per_date["share"] > STALE_SHARE].sort_index()
    return {"stale_dates": len(hits),
            "stale_rows": int(hits["same"].sum()),
            "rows_identical_to_previous_bar_any_date": int(frame["_same"].sum()),
            "stale_date_list": [f"{d} ({int(r.same)}/{int(r.comparable)})" for d, r in hits.iterrows()]}


def missing_sessions(df: Any, sessions: set[date], *, label: str, lo: date, hi: date) -> dict[str, Any]:
    """Sessions in [lo, hi] with no bar for any symbol, and per-symbol holes."""
    import pandas as pd

    present = set(df["date"].unique())
    in_range = sorted(d for d in sessions if lo <= d <= hi)
    lake_missing = [d for d in in_range if d not in present]
    holes_total = 0
    holes_by_symbol: Counter = Counter()
    holes_by_date: Counter = Counter()
    sess_index = pd.Index(in_range)
    for symbol, g in df.groupby("symbol"):
        first, last = g["date"].min(), g["date"].max()
        lo_i, hi_i = sess_index.searchsorted(first), sess_index.searchsorted(last, side="right")
        expected = in_range[lo_i:hi_i]
        if not expected:
            continue
        have = set(g["date"])
        miss = [d for d in expected if d not in have]
        if miss:
            holes_total += len(miss)
            holes_by_symbol[symbol] = len(miss)
            for d in miss:
                holes_by_date[d] += 1
    return {"session_list": label, "window": [lo.isoformat(), hi.isoformat()], "sessions_in_window": len(in_range),
            "sessions_with_no_bar_for_any_symbol": len(lake_missing),
            "sessions_with_no_bar_list": [d.isoformat() for d in lake_missing[:60]],
            "symbol_session_holes": holes_total, "symbols_with_holes": len(holes_by_symbol),
            "worst_symbols": [f"{s} ({n})" for s, n in holes_by_symbol.most_common(MAX_EXAMPLES)],
            "dates_most_symbols_missing": [f"{d} ({n})" for d, n in holes_by_date.most_common(MAX_EXAMPLES)]}


def prev_close_continuity(df: Any, ledger: dict[str, set[date]]) -> dict[str, Any]:
    s = df[df["prev_close"].notna()].sort_values(["symbol", "date"]).copy()
    if s.empty:
        return {"rows_compared": 0}
    s["lake_prev"] = s.groupby("symbol")["close"].shift(1)
    s = s[s["lake_prev"].notna() & (s["lake_prev"] > 0)]
    s["dev"] = (s["prev_close"] / s["lake_prev"] - 1).abs()
    bad = s[s["dev"] > PREV_CLOSE_TOLERANCE]
    on_ledger = bad.apply(lambda r: r["date"] in ledger.get(r["symbol"], ()), axis=1) if len(bad) else []
    explained = int(sum(on_ledger)) if len(bad) else 0
    by_date = Counter(bad["date"])
    return {"rows_compared": len(s), "tolerance": PREV_CLOSE_TOLERANCE,
            "breaks": len(bad), "breaks_on_ledger_ex_dates": explained,
            "breaks_share": round(len(bad) / len(s), 6) if len(s) else None,
            "dates_with_most_breaks": [f"{d} ({n})" for d, n in by_date.most_common(MAX_EXAMPLES)],
            "examples": [f"{r.symbol} {r.date}: PREV_CLOSE {r.prev_close} vs lake {r.lake_prev}"
                         for r in bad.head(MAX_EXAMPLES).itertuples()]}


def coverage_by_year(df: Any) -> list[dict[str, Any]]:
    years = df.assign(year=[d.year for d in df["date"]]).groupby("year")
    return [{"year": int(y), "symbols": int(g["symbol"].nunique()), "rows": len(g),
             "dates": int(g["date"].nunique())} for y, g in years]


def basic(df: Any) -> dict[str, Any]:
    dup = df.duplicated(["symbol", "date"], keep=False)
    o, h, lo, c = df["open"], df["high"], df["low"], df["close"]
    null_ohlc = (o.isna() | h.isna() | lo.isna() | c.isna())
    nonpos = ((o <= 0) | (h <= 0) | (lo <= 0) | (c <= 0))
    invalid = ~((lo <= o) & (o <= h) & (lo <= c) & (c <= h)) & ~null_ohlc
    zero_vol = df["volume"].fillna(0) <= 0
    isin_null = df["isin"].isna() | (df["isin"].astype("string").fillna("") == "")
    return {"rows": len(df), "symbols": int(df["symbol"].nunique()), "first_date": str(df["date"].min()),
            "last_date": str(df["date"].max()), "distinct_dates": int(df["date"].nunique()),
            "duplicate_symbol_date_rows": int(dup.sum()),
            "null_ohlc_rows": int(null_ohlc.sum()), "nonpositive_price_rows": int(nonpos.sum()),
            "invalid_ohlc_rows": int(invalid.sum()),
            "invalid_ohlc_examples": [f"{r.symbol} {r.date}: O={r.open} H={r.high} L={r.low} C={r.close}"
                                      for r in df[invalid].head(MAX_EXAMPLES).itertuples()],
            "zero_volume_rows": int(zero_vol.sum()), "zero_volume_symbols": int(df.loc[zero_vol, "symbol"].nunique()),
            "rows_without_isin": int(isin_null.sum()),
            "rows_without_isin_by_year": dict(sorted(
                (str(y), int(n)) for y, n in Counter(d.year for d in df.loc[isin_null, "date"]).items()))}


def us_adjustment_checks(df: Any) -> dict[str, Any]:
    """adj_close / close should never fall over time for one symbol (dividends only raise it)."""
    s = df[df["adj_close"].notna()].sort_values(["symbol", "date"]).copy()
    if s.empty:
        return {"rows_with_adj_close": 0}
    s["ratio"] = s["adj_close"] / s["close"]
    s["prev_ratio"] = s.groupby("symbol")["ratio"].shift(1)
    falls = s[(s["prev_ratio"].notna()) & (s["ratio"] < s["prev_ratio"] * (1 - 1e-3))]
    above = s[s["ratio"] > 1 + 1e-6]
    return {"rows_with_adj_close": len(s), "ratio_falls_over_0_1pct": len(falls),
            "ratio_fall_examples": [f"{r.symbol} {r.date}: {r.prev_ratio:.6f} -> {r.ratio:.6f}"
                                    for r in falls.head(MAX_EXAMPLES).itertuples()],
            "adj_close_above_close_rows": len(above)}


def compare_roots(legacy: Any, corrected: Any) -> dict[str, Any]:
    leg = legacy[legacy["segment"] == "EQ"]
    keys = ["symbol", "date"]
    cols = [*keys, "open", "high", "low", "close", "volume"]
    m = leg[cols].merge(corrected[cols], on=keys, how="outer",
        suffixes=("_l", "_c"), indicator=True)
    only_l = m[m["_merge"] == "left_only"]
    only_c = m[m["_merge"] == "right_only"]
    both = m[m["_merge"] == "both"]
    diff = both[(both["close_l"] != both["close_c"]) | (both["open_l"] != both["open_c"])
                | (both["volume_l"] != both["volume_c"])]
    lo = corrected["date"].min()
    only_l_in_window = only_l[only_l["date"] >= lo]
    dl = Counter(only_l_in_window["date"])
    dc = Counter(only_c["date"])
    return {"corrected_window_start": str(lo),
            "rows_only_in_legacy_within_corrected_window": len(only_l_in_window),
            "dates_only_in_legacy_within_window": len([d for d in dl if d not in set(corrected["date"])]),
            "legacy_only_dates_top": [f"{d} ({n})" for d, n in dl.most_common(MAX_EXAMPLES)],
            "rows_only_in_corrected": len(only_c),
            "corrected_only_dates_top": [f"{d} ({n})" for d, n in dc.most_common(MAX_EXAMPLES)],
            "common_rows": len(both), "common_rows_with_different_values": len(diff),
            "different_value_examples": [f"{r.symbol} {r.date}: close {r.close_l} vs {r.close_c}"
                                         for r in diff.head(MAX_EXAMPLES).itertuples()]}


def verify_snapshots(data_root: Path, lakes: list[str]) -> list[dict[str, Any]]:
    """Rehash every snapshot manifest under each lake root (``qe.data.snapshot.verify_snapshot``)."""
    from qe.data.snapshot import verify_snapshot

    out = []
    for lake in lakes:
        root = data_root / lake
        for path in sorted((root / "_snapshots").glob("ds-*.json")):
            manifest = json.loads(path.read_text(encoding="utf-8"))
            problems = verify_snapshot(root, manifest)
            years = Counter(p.split("year=")[1][:4] if "year=" in p else "other" for p in problems)
            out.append({"lake": lake, "snapshot_id": manifest.get("snapshot_id"), "created_utc": manifest.get("created_utc"),
                        "files": manifest.get("n_files"), "problems": len(problems), "problem_years": dict(years),
                        "examples": problems[:3], "scope": manifest.get("scope")})
    return out


# ── driver ────────────────────────────────────────────────────────────────────
def scan(data_root: Path, keys: list[str], *, hydrate: bool, suite: bool = True,
         snapshots: bool = True) -> dict[str, Any]:
    cal = NseCalendar.load()
    ledger = load_ledger_dates()
    report: dict[str, Any] = {
        "generated_utc": datetime.now(UTC).isoformat(timespec="seconds"),
        "calendar": {"version": "v1", "coverage": [d.isoformat() for d in cal.coverage]},
        "roots": {}}
    frames: dict[str, Any] = {}
    for key in keys:
        spec = ROOTS[key]
        print(f"[scan] reading {spec.label} …", file=sys.stderr)
        df, facts = read_root(data_root, spec, hydrate=hydrate)
        frames[key] = df
        lo, hi = df["date"].min(), df["date"].max()
        segment_of = dict(zip(df["symbol"], df["segment"], strict=False))
        root: dict[str, Any] = {"label": spec.label, "schema": facts}
        segments = {}
        for seg, g in df.groupby("segment"):
            segments[seg] = basic(g)
        root["segments"] = segments
        eq = df[df["segment"] == "EQ"]
        if spec.market == "NSE":
            bse = exchange_sessions("XBOM", lo, hi)
            root["non_session_bars"] = non_session_bars(eq, market="NSE", cal=cal, us_sessions=None,
                                                        bse_sessions=bse)
            c_lo, c_hi = max(lo, cal.coverage[0]), min(hi, cal.coverage[1])
            root["missing_sessions_calendar_v1"] = missing_sessions(
                eq, cal.sessions(), label="calendar v1 CONFIRMED sessions", lo=c_lo, hi=c_hi)
            if bse is not None and lo < cal.coverage[0]:
                root["missing_sessions_pre_coverage_bse"] = missing_sessions(
                    eq, bse, label="exchange_calendars XBOM (corroborating only)", lo=lo,
                    hi=min(hi, cal.coverage[0]))
            root["prev_close_continuity"] = prev_close_continuity(eq, ledger)
            cal_list = sorted(cal.sessions())
        else:
            xnys = exchange_sessions("XNYS", lo, hi)
            root["non_session_bars"] = non_session_bars(eq, market="US", cal=None, us_sessions=xnys,
                                                        bse_sessions=None)
            if xnys is not None:
                root["missing_sessions_xnys"] = missing_sessions(eq, xnys, label="exchange_calendars XNYS",
                                                                 lo=lo, hi=hi)
            root["adjustment"] = us_adjustment_checks(eq)
            cal_list = sorted(xnys) if xnys is not None else None
        root["stale_dates"] = stale_dates(eq)
        root["coverage_by_year"] = coverage_by_year(eq)
        if suite:
            print(f"[scan] per-symbol suite on {eq['symbol'].nunique()} symbols …", file=sys.stderr)
            root["data_quality_suite"] = per_symbol_suite(
                df, segment_of=segment_of, calendar=cal_list,
                ledger=ledger if spec.market == "NSE" else {}, source="bhavcopy" if spec.market == "NSE" else "yahoo")
        report["roots"][key] = root
    if "legacy" in frames and "corrected" in frames:
        report["corrected_vs_legacy"] = compare_roots(frames["legacy"], frames["corrected"])
    if snapshots:
        print("[scan] verifying every snapshot manifest …", file=sys.stderr)
        report["snapshots"] = verify_snapshots(data_root, sorted({ROOTS[k].lake for k in keys}))
    return report


def _md_table(rows: list[list[Any]], header: list[str]) -> list[str]:
    out = ["| " + " | ".join(header) + " |", "|" + "|".join("---" for _ in header) + "|"]
    out += ["| " + " | ".join(str(c).replace("|", "\\|") for c in r) + " |" for r in rows]
    return out


def render_markdown(rep: dict[str, Any]) -> str:
    L: list[str] = ["# E03-S1 — Full local quality scan of the daily lake roots", "",
                    f"Generated {rep['generated_utc']} by `scripts/backtest/lake_quality_scan.py` "
                    "(read-only; the raw numbers are in the JSON next to this file).", ""]
    for root in rep["roots"].values():
        L += [f"## {root['label']}", ""]
        L += _md_table([[seg, s["rows"], s["symbols"], s["first_date"], s["last_date"], s["distinct_dates"],
                         s["duplicate_symbol_date_rows"], s["null_ohlc_rows"], s["nonpositive_price_rows"],
                         s["invalid_ohlc_rows"], s["zero_volume_rows"], s["rows_without_isin"]]
                        for seg, s in root["segments"].items()],
                       ["Segment", "Rows", "Symbols", "First", "Last", "Dates", "Dup (sym,date)", "Null OHLC",
                        "Price <= 0", "Invalid OHLC", "Zero volume", "No ISIN"])
        L += ["", f"Files {root['schema']['files']}; timestamp types {root['schema']['timestamp_types']}; "
              f"time of day {root['schema']['time_of_day']}; column sets {len(root['schema']['column_sets'])}.", ""]
        ns = root["non_session_bars"]
        L += ["**Non-session bars.**", ""]
        for k, v in ns.items():
            if isinstance(v, list):
                if v:
                    L.append(f"- {k}: {', '.join(map(str, v))}")
            else:
                L.append(f"- {k}: {v}")
        L.append("")
        for mk in ("missing_sessions_calendar_v1", "missing_sessions_pre_coverage_bse", "missing_sessions_xnys"):
            if mk in root:
                m = root[mk]
                L += [f"**Missing sessions — {m['session_list']} ({m['window'][0]} … {m['window'][1]}).**", "",
                      f"- sessions in window {m['sessions_in_window']}; sessions with no bar for any symbol "
                      f"{m['sessions_with_no_bar_for_any_symbol']}"
                      + (f" ({', '.join(m['sessions_with_no_bar_list'][:40])})" if m["sessions_with_no_bar_list"] else ""),
                      f"- per-symbol holes between first and last bar: {m['symbol_session_holes']} across "
                      f"{m['symbols_with_holes']} symbols; worst {', '.join(m['worst_symbols'])}",
                      f"- dates with most symbols missing: {', '.join(m['dates_most_symbols_missing'])}", ""]
        st = root["stale_dates"]
        L += [f"**Stale dates** (more than {STALE_SHARE:.0%} of symbols repeat the previous bar exactly): "
              f"{st['stale_dates']} dates, {st['stale_rows']} rows. Rows identical to the previous bar on any "
              f"date: {st['rows_identical_to_previous_bar_any_date']}.", ""]
        if st["stale_date_list"]:
            L += [f"- {', '.join(st['stale_date_list'][:80])}", ""]
        if "prev_close_continuity" in root:
            pc = root["prev_close_continuity"]
            L += [f"**prev_close continuity** (tolerance {pc.get('tolerance')}): {pc.get('breaks')} breaks in "
                  f"{pc.get('rows_compared')} rows ({pc.get('breaks_share')}); "
                  f"{pc.get('breaks_on_ledger_ex_dates')} on ledger ex-dates. Dates with most breaks: "
                  f"{', '.join(pc.get('dates_with_most_breaks', []))}.", ""]
        if "adjustment" in root:
            a = root["adjustment"]
            L += [f"**adj_close / close ratio**: {a['rows_with_adj_close']} rows; falls > 0.1% {a['ratio_falls_over_0_1pct']}"
                  f"; adj_close above close {a['adj_close_above_close_rows']}.", ""]
        if "data_quality_suite" in root:
            q = root["data_quality_suite"]
            L += ["**Per-symbol suite (`data_quality.run_quality_checks`)**", ""]
            L += _md_table([[k, q["symbols_flagged_by_check"].get(k, 0), v,
                             "; ".join(q["examples"].get(k, [])[:3])]
                            for k, v in q["rows_flagged_by_check"].items()],
                           ["Check", "Symbols", "Rows / items", "Examples"])
            L += ["", f"Symbols with at least one ERROR finding: {q['symbols_with_an_error']}.", ""]
        L += ["**Coverage by year**", ""]
        L += _md_table([[c["year"], c["symbols"], c["rows"], c["dates"]] for c in root["coverage_by_year"]],
                       ["Year", "Symbols", "Rows", "Dates"])
        L.append("")
    if rep.get("snapshots"):
        bad = [x for x in rep["snapshots"] if x["problems"]]
        L += ["## Snapshot verification", "",
              f"{len(rep['snapshots'])} manifests rehashed; {len(bad)} no longer verify.", ""]
        L += _md_table([[x["lake"], x["snapshot_id"], x["created_utc"], x["files"], x["problems"],
                         json.dumps(x["problem_years"])] for x in rep["snapshots"]],
                       ["Lake", "Snapshot", "Created", "Files", "Not matching", "By year"])
        L.append("")
    if "corrected_vs_legacy" in rep:
        c = rep["corrected_vs_legacy"]
        L += ["## Corrected against legacy (segment EQ)", ""]
        for k, v in c.items():
            L.append(f"- {k}: {', '.join(map(str, v)) if isinstance(v, list) else v}")
        L.append("")
    return "\n".join(L) + "\n"


FINDINGS = "## Headline findings"


def keep_findings(new_md: str, old_path: Path) -> str:
    """Carry a hand-written "Headline findings" section of an earlier report into the new one."""
    if not old_path.is_file():
        return new_md
    old = old_path.read_text(encoding="utf-8")
    start = old.find(FINDINGS)
    if start < 0:
        return new_md
    end = old.find("\n## ", start + len(FINDINGS))
    section = old[start:end if end >= 0 else len(old)].rstrip() + "\n\n"
    first = new_md.find("\n## ")
    return new_md[: first + 1] + section + new_md[first + 1:] if first >= 0 else new_md + "\n" + section


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--roots", default="legacy,corrected,us")
    p.add_argument("--data-root", type=Path, default=DATA_ROOT)
    p.add_argument("--hydrate", action="store_true", help="download iCloud-evicted lake files first")
    p.add_argument("--no-suite", action="store_true", help="skip the per-symbol data_quality suite")
    p.add_argument("--no-snapshots", action="store_true", help="skip rehashing the snapshot manifests")
    p.add_argument("--out-md", type=Path, default=EVIDENCE / "E03-S1-lake-quality-scan.md")
    p.add_argument("--out-json", type=Path, default=EVIDENCE / "E03-S1-lake-quality-scan.json")
    a = p.parse_args(argv)
    keys = [k.strip() for k in a.roots.split(",") if k.strip()]
    unknown = [k for k in keys if k not in ROOTS]
    if unknown:
        p.error(f"unknown roots {unknown}; choose from {sorted(ROOTS)}")
    try:
        rep = scan(a.data_root, keys, hydrate=a.hydrate, suite=not a.no_suite, snapshots=not a.no_snapshots)
    except eviction.EvictedFilesError as exc:
        print(exc, file=sys.stderr)
        return 1
    a.out_json.write_text(json.dumps(rep, indent=1, sort_keys=False, default=str) + "\n", encoding="utf-8")
    a.out_md.write_text(keep_findings(render_markdown(rep), a.out_md), encoding="utf-8")
    print(f"wrote {a.out_md} and {a.out_json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
