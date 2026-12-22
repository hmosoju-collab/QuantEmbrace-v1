#!/usr/bin/env python3
"""E10-S1 gate report: is FMP's US daily price backfill fit to become ``lake_v2/us-fmp-v1``?

    python scripts/backtest/fmp_price_gate.py [--ingest-date YYYY-MM-DD] [--hydrate]
                                              [--preview-dir DIR] [--out-md FILE] [--out-json FILE]

Reads, never writes, the quarantine ingests (``eod_full``, ``eod_dividend_adjusted``,
``delisted_companies``, ``sp500_constituent_history``), the universe lists in
``docs/fmp/evidence/universes/`` and the Yahoo-sourced US lake. Writes the two report files
and, with ``--preview-dir`` (a NEW directory outside the lake), the curated Parquet for the
97 symbols the Yahoo lake also holds, which it then reads back with ``qe``'s own lake reader.
No network, no key, no promotion: this report is what a person reads before deciding
whether to approve the ingest in ``governance/providers/fmp-datasets.toml``.

The rule (declared 2026-12-22T16:25Z, before any ``eod_full`` data had landed; the
fetch log shows the price datasets started after this time). It is not changed after the
results are seen; a different rule would be a new, dated declaration.

    G1 agreement, returns space (gating). For each of the 97 symbols in both FMP and the
       Yahoo lake: join the two close series on date, take close-to-close returns over the
       same pairs of dates, and count the returns that agree within 10 bps absolute
       (|r_fmp - r_yahoo| <= 0.0010). A symbol passes at >= 99.0%. A symbol that misses
       may still pass on the rounding-aware rule: >= 99.9% agree within 10 bps plus the
       largest error two-decimal rounding can cause, B = 0.005/c(t-1) + 0.005/c(t) on
       FMP's prices. G1 passes when every overlap symbol passes one of the two rules.
       A symbol with fewer than 250 common returns is reported, not judged.
    G2 integrity (gating). No duplicate (symbol, date); no missing or non-positive
       open/high/low/close (the curator refuses a build that has one); rows that break
       low <= open, close <= high are at most 0.01% of rows.
    G3 calendar (gating). Bars on days NYSE was closed (weekends and holidays per
       exchange_calendars XNYS) are at most 0.01% of rows. The curator leaves every such
       bar out of the build regardless; this report lists them.
    G4 missing sessions (gating). Pooled over symbols, the NYSE sessions between each
       symbol's first and last FMP bar that have no bar are at most 0.5% of expected
       symbol-sessions. Symbols above 5% are listed, not judged.
    G5 delisted names (gating). Of the universe symbols that appear in FMP's delisted list
       on a US exchange and have bars, at least 90% have their last bar no more than 10
       calendar days before, and no more than 3 calendar days after, the delisting date.
    I1 total return (informational). The same comparison as G1 on FMP
       ``eod_dividend_adjusted`` adjClose against the Yahoo lake's adj_close.
    I2 rounding (informational). Distribution of return differences; share of FMP bars
       priced so low that two-decimal rounding alone can exceed 10 bps on a daily return.
    I3 coverage (informational). How many of the 1,653 universe symbols returned no bars,
       and how many of those left the S&P 500 before 2020 according to FMP's
       constituent history.

Verdict: PASS when G1-G5 all pass; FAIL otherwise. PASS is a recommendation; a person
approves or rejects the dataset in the registry.

Session list: exchange_calendars XNYS is the session calendar. A second calendar is
DERIVED from the FMP bars themselves (a date is an observed session when at least half of
the symbols listed on that date have a bar); the report shows where the two disagree.
"""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from datetime import UTC, date, datetime
import itertools
import json
from pathlib import Path
import sys
from typing import Any

_REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_REPO / "services"))
sys.path.insert(1, str(_REPO))
sys.path.insert(2, str(_REPO / "scripts" / "backtest"))

from backtesting import eviction  # noqa: E402
from backtesting.providers.fmp import LANDING_ROOT, load_fmp_catalog  # noqa: E402
from backtesting.providers.validate import REPORT_JSON, IngestView  # noqa: E402

DATA_ROOT = _REPO / "backtest-data"
EVIDENCE = _REPO / "docs" / "fmp" / "evidence"
UNIVERSES = EVIDENCE / "universes"

RULE = {
    "declared_utc": "2026-12-22T16:25:00Z",
    "G1": {"return_tolerance": 0.0010, "symbol_share": 0.99, "rounding_aware_share": 0.999, "min_common_returns": 250},
    "G2": {"invalid_ohlc_max_share": 0.0001},
    "G3": {"closed_day_bars_max_share": 0.0001},
    "G4": {"missing_sessions_max_share": 0.005, "symbol_list_above": 0.05},
    "G5": {"days_before": 10, "days_after": 3, "min_share": 0.90},
}
US_EXCHANGES = {"NYSE", "NASDAQ", "AMEX", "NYSEARCA", "NYSEAMERICAN", "BATS", "CBOE"}
MAX_LIST = 40


# ── reading the quarantine ────────────────────────────────────────────────────
def ingest_dir(dataset: str, ingest_date: str | None) -> Path:
    base = LANDING_ROOT / f"dataset={dataset}"
    if ingest_date:
        return base / f"ingest_date={ingest_date}"
    dates = sorted(p.name for p in base.glob("ingest_date=*")) if base.is_dir() else []
    if not dates:
        raise SystemExit(f"no ingest of {dataset} under {base}")
    return base / dates[-1]


def open_view(dataset: str, path: Path) -> IngestView:
    spec = load_fmp_catalog()[dataset]
    view = IngestView(spec, path, ingest_ref=str(path.relative_to(DATA_ROOT)))
    if view.structural_errors():
        raise SystemExit(f"{dataset}: the ingest is damaged: " + "; ".join(f.message for f in view.structural_errors()))
    return view


def gate_report_of(path: Path) -> dict[str, Any] | None:
    f = path / REPORT_JSON
    if not f.is_file():
        return None
    rep = json.loads(f.read_text(encoding="utf-8"))
    return {"verdict": rep.get("verdict"), "content_fingerprint": rep.get("content_fingerprint"),
            "errors": rep.get("errors"), "warnings": rep.get("warnings"), "rows": (rep.get("counts") or {}).get("rows")}


def load_bars(view: IngestView, fields: tuple[str, ...]) -> tuple[Any, dict[str, int]]:
    """Every bar of a price ingest as a DataFrame (symbol, date, *fields); also rows per requested symbol."""
    import pandas as pd

    frames = []
    asked: Counter = Counter()
    for resp in view.responses():
        sym = str(resp.params.get("symbol"))
        asked[sym] += len(resp.records)
        if not resp.records:
            continue
        part = pd.DataFrame.from_records(resp.records, columns=["date", *fields])
        part.insert(0, "symbol", sym)
        frames.append(part)
    if not frames:
        return pd.DataFrame(columns=["symbol", "date", *fields]), dict(asked)
    df = pd.concat(frames, ignore_index=True)
    df["date"] = pd.to_datetime(df["date"]).dt.date
    for f in fields:
        df[f] = pd.to_numeric(df[f], errors="coerce")
    return df, dict(asked)


def read_list(path: Path) -> list[str]:
    return [s.strip() for s in path.read_text(encoding="utf-8").splitlines() if s.strip() and not s.startswith("#")]


# ── sessions ─────────────────────────────────────────────────────────────────
def xnys(start: date, end: date) -> set[date]:
    import exchange_calendars as xcals

    cal = xcals.get_calendar("XNYS", start=min(start, date(1990, 1, 2)).isoformat())
    lo, hi = max(start, cal.first_session.date()), min(end, cal.last_session.date())
    return {ts.date() for ts in cal.sessions_in_range(lo.isoformat(), hi.isoformat())} if lo <= hi else set()


def derived_sessions(df: Any) -> tuple[set[date], dict[date, float]]:
    """Dates on which at least half of the symbols listed then have a bar."""
    import numpy as np
    import pandas as pd

    span = df.groupby("symbol")["date"].agg(["min", "max"])
    all_days = pd.date_range(df["date"].min(), df["date"].max(), freq="D").date
    starts = Counter(span["min"])
    ends = Counter(span["max"])
    present = df.groupby("date").size()
    alive, share = 0, {}
    for d in all_days:
        alive += starts.get(d, 0)
        n = int(present.get(d, 0))
        share[d] = n / alive if alive else 0.0
        alive -= ends.get(d, 0)
    days = {d for d, s in share.items() if s >= 0.5}
    return days, {d: float(np.round(s, 4)) for d, s in share.items()}


# ── checks ───────────────────────────────────────────────────────────────────
def integrity(df: Any) -> dict[str, Any]:
    dup = df.duplicated(["symbol", "date"], keep=False)
    o, h, lo, c = df["open"], df["high"], df["low"], df["close"]
    missing = o.isna() | h.isna() | lo.isna() | c.isna()
    nonpos = (o <= 0) | (h <= 0) | (lo <= 0) | (c <= 0)
    invalid = ~missing & ~((lo <= o) & (o <= h) & (lo <= c) & (c <= h))
    zero_vol = df["volume"].fillna(0) <= 0
    share = float(invalid.sum()) / len(df) if len(df) else 0.0
    ok = int(dup.sum()) == 0 and int(missing.sum()) == 0 and int(nonpos.sum()) == 0 \
        and share <= RULE["G2"]["invalid_ohlc_max_share"]
    ex = lambda mask: [f"{r.symbol} {r.date} O={r.open} H={r.high} L={r.low} C={r.close}"  # noqa: E731
                       for r in df[mask].head(MAX_LIST).itertuples()]
    dupes = []
    for (sym, day), grp in df[dup].groupby(["symbol", "date"], sort=True):
        same = len(grp[["open", "high", "low", "close", "volume"]].drop_duplicates()) == 1
        dupes.append({"symbol": sym, "date": str(day), "bars": len(grp),
                      "kind": "identical" if same else "conflicting",
                      "closes": sorted({float(c) for c in grp["close"]}),
                      "volumes": sorted({float(v) for v in grp["volume"]})})
    return {"pass": ok, "rows": len(df), "duplicate_rows": int(dup.sum()),
            "duplicate_dates": len(dupes), "duplicate_symbols": sorted({d["symbol"] for d in dupes}),
            "duplicate_list": dupes, "missing_ohlc_rows": int(missing.sum()),
            "nonpositive_rows": int(nonpos.sum()), "nonpositive_symbols": int(df.loc[nonpos, "symbol"].nunique()),
            "nonpositive_examples": ex(nonpos), "invalid_ohlc_rows": int(invalid.sum()),
            "invalid_ohlc_share": round(share, 8), "invalid_ohlc_examples": ex(invalid),
            "zero_volume_rows": int(zero_vol.sum())}


def calendar_checks(df: Any, sessions: set[date]) -> dict[str, Any]:
    closed = ~df["date"].isin(sessions)
    weekend = df["date"].map(lambda d: d.weekday() >= 5)
    share = float(closed.sum()) / len(df) if len(df) else 0.0
    by_date = Counter(df.loc[closed, "date"])
    return {"pass": share <= RULE["G3"]["closed_day_bars_max_share"],
            "closed_day_rows": int(closed.sum()), "closed_day_share": round(share, 8),
            "weekend_rows": int(weekend.sum()), "closed_dates": len(by_date),
            "closed_dates_list": [f"{d} ({n})" for d, n in sorted(by_date.items())[:MAX_LIST]],
            "closed_rows_examples": [f"{r.symbol} {r.date}" for r in df[closed].head(MAX_LIST).itertuples()]}


def missing_sessions(df: Any, sessions: set[date]) -> dict[str, Any]:
    import bisect

    ordered = sorted(sessions)
    expected_total = missing_total = 0
    worst: list[tuple[float, str, int, int]] = []
    gaps: list[str] = []
    for sym, g in df[df["date"].isin(sessions)].groupby("symbol"):
        days = sorted(set(g["date"]))
        i, j = bisect.bisect_left(ordered, days[0]), bisect.bisect_right(ordered, days[-1])
        expected = j - i
        miss = expected - len(days)
        expected_total += expected
        missing_total += miss
        if expected >= 250 and miss / expected > RULE["G4"]["symbol_list_above"]:
            worst.append((miss / expected, sym, miss, expected))
        # the longest run of missing sessions (possible suspension or ticker reuse)
        pos = [bisect.bisect_left(ordered, d) for d in days]
        longest = max((b - a - 1 for a, b in itertools.pairwise(pos)), default=0)
        if longest >= 20:
            gaps.append(f"{sym} ({longest} sessions)")
    share = missing_total / expected_total if expected_total else 0.0
    worst.sort(reverse=True)
    return {"pass": share <= RULE["G4"]["missing_sessions_max_share"], "expected_symbol_sessions": expected_total,
            "missing_symbol_sessions": missing_total, "missing_share": round(share, 6),
            "symbols_above_5pct": len(worst),
            "symbols_above_5pct_list": [f"{s} {m}/{e} ({r:.1%})" for r, s, m, e in worst[:MAX_LIST]],
            "symbols_with_a_run_of_20_or_more_missing_sessions": len(gaps),
            "long_runs_examples": gaps[:MAX_LIST]}


def compare_returns(fmp: Any, lake: Any, *, fmp_col: str, lake_col: str) -> dict[str, Any]:
    """Per symbol agreement of close-to-close returns over the same date pairs (G1 / I1)."""
    import numpy as np

    tol = RULE["G1"]["return_tolerance"]
    rows, pooled_diffs, pooled_bounds = [], [], []
    for sym in sorted(set(fmp["symbol"]) & set(lake["symbol"])):
        a = fmp[fmp["symbol"] == sym][["date", fmp_col]].rename(columns={fmp_col: "f"})
        b = lake[lake["symbol"] == sym][["date", lake_col]].rename(columns={lake_col: "y"})
        m = a.merge(b, on="date").sort_values("date").dropna()
        if len(m) < 2:
            rows.append({"symbol": sym, "common_returns": 0, "judged": False})
            continue
        f, y = m["f"].to_numpy(), m["y"].to_numpy()
        rf, ry = f[1:] / f[:-1] - 1, y[1:] / y[:-1] - 1
        diff = np.abs(rf - ry)
        bound = 0.005 / f[:-1] + 0.005 / f[1:]
        n = len(diff)
        within = float((diff <= tol).mean())
        within_r = float((diff <= tol + bound).mean())
        lvl = float((np.abs(f / y - 1) <= 0.001).mean())
        judged = n >= RULE["G1"]["min_common_returns"]
        passes = within >= RULE["G1"]["symbol_share"]
        passes_r = within_r >= RULE["G1"]["rounding_aware_share"]
        worst_i = np.argsort(-diff)[:3]
        dates = m["date"].to_numpy()[1:]
        rows.append({"symbol": sym, "common_returns": n, "judged": judged, "within_10bps": round(within, 6),
                     "within_10bps_plus_rounding": round(within_r, 6), "level_within_0_1pct": round(lvl, 6),
                     "pass": bool(passes), "pass_rounding_aware": bool(passes_r),
                     "first_common": str(m["date"].iloc[0]), "last_common": str(m["date"].iloc[-1]),
                     "worst": [f"{dates[i]}: fmp {rf[i]:+.5f} lake {ry[i]:+.5f}" for i in worst_i]})
        pooled_diffs.append(diff)
        pooled_bounds.append(bound)
    judged = [r for r in rows if r.get("judged")]
    ok = all(r["pass"] or r["pass_rounding_aware"] for r in judged) and len(judged) > 0
    allv = np.concatenate(pooled_diffs) if pooled_diffs else np.array([])
    allb = np.concatenate(pooled_bounds) if pooled_bounds else np.array([])
    q = (lambda p: float(np.quantile(allv, p))) if len(allv) else (lambda p: None)
    return {"pass": bool(ok), "symbols_compared": len(rows), "symbols_judged": len(judged),
            "symbols_pass_strict": sum(1 for r in judged if r["pass"]),
            "symbols_pass_only_rounding_aware": sum(1 for r in judged if not r["pass"] and r["pass_rounding_aware"]),
            "symbols_fail": [r["symbol"] for r in judged if not (r["pass"] or r["pass_rounding_aware"])],
            "symbols_not_judged": [r["symbol"] for r in rows if not r.get("judged")],
            "pooled_returns": len(allv),
            "pooled_within_10bps": round(float((allv <= RULE["G1"]["return_tolerance"]).mean()), 6) if len(allv) else None,
            "abs_diff_quantiles": {"p50": q(0.5), "p90": q(0.9), "p99": q(0.99), "p999": q(0.999),
                                   "max": float(allv.max()) if len(allv) else None},
            "returns_where_rounding_bound_exceeds_10bps": round(float((allb > 0.001).mean()), 6) if len(allb) else None,
            "per_symbol": rows}


def shifted_weeks(df: Any, *, min_symbols: int = 10) -> dict[str, Any]:
    """Found AFTER the rule was declared (informational): symbol-weeks with a Sunday bar and no Friday
    bar, i.e. that symbol's week is dated one day early. Weeks with at least ``min_symbols`` such
    symbols are listed as ranges."""
    import numpy as np
    import pandas as pd

    days = pd.to_datetime(df["date"]).to_numpy().astype("datetime64[D]").astype(np.int64)
    wd = (days + 3) % 7  # 1970-01-01 was a Thursday; Monday = 0
    week = days - (wd + 1) % 7  # the Sunday that starts the week
    frame = pd.DataFrame({"week": week, "sun": wd == 6, "fri": wd == 4, "symbol": df["symbol"].to_numpy()})
    sw = frame.groupby(["week", "symbol"]).agg(sun=("sun", "any"), fri=("fri", "any"), rows=("sun", "size"))
    shifted = sw[sw["sun"] & ~sw["fri"]]
    per_week = shifted.groupby(level="week").agg(symbols=("rows", "size"), rows=("rows", "sum"))
    listed = per_week[per_week["symbols"] >= min_symbols]
    ranges: list[list[int]] = []
    for w in listed.index:
        if ranges and w - ranges[-1][1] == 7:
            ranges[-1][1] = int(w)
        else:
            ranges.append([int(w), int(w)])
    as_day = lambda x: str(date.fromordinal(date(1970, 1, 1).toordinal() + int(x)))  # noqa: E731
    return {"found_after_rule": True, "weeks": len(listed), "symbol_weeks": len(shifted),
            "rows": int(shifted["rows"].sum()),
            "symbols": int(shifted.index.get_level_values("symbol").nunique()),
            "ranges_by_week_start": [f"{as_day(a)} … {as_day(b)}" for a, b in ranges],
            "symbols_per_listed_week": {as_day(w): int(n) for w, n in listed["symbols"].items()}}


def row_dict_bytes(n: int = 20_000) -> int:
    """Measured memory of one curated row dict (with its own values), from the real curator."""
    import tracemalloc

    from backtesting.providers.fmp import curators_prices as cp

    day = date(2000, 1, 3)
    bars = {"X": {}}
    while len(bars["X"]) < n:
        if day.weekday() < 5:
            bars["X"][day] = (10.01, 10.5, 9.99, 10.25, 123456, "quarantine/fmp/x#" + "0" * 64,
                              datetime(2026, 12, 22, tzinfo=UTC))
        day = date.fromordinal(day.toordinal() + 1)
    files = cp.CuratedFiles(bars, set(bars["X"]), None)
    tracemalloc.start()
    rows = [r for rel in files for r in files[rel]]
    size, _peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    return int(size / len(rows))


def rounding_profile(df: Any) -> dict[str, Any]:
    c = df["close"]
    bound = 0.01 / c  # two roundings of up to half a cent each, at the same price level
    buckets = {"below_1": int((c < 1).sum()), "1_to_5": int(((c >= 1) & (c < 5)).sum()),
               "5_to_10": int(((c >= 5) & (c < 10)).sum()), "10_and_above": int((c >= 10).sum())}
    years = df.assign(y=[d.year for d in df["date"]], hit=(bound > 0.001))
    by_decade = years.groupby(years["y"] // 10 * 10)["hit"].mean().round(4)
    two_dp = (df["close"] * 100 - (df["close"] * 100).round()).abs() < 1e-6
    return {"rows": len(df), "closes_with_at_most_two_decimals": round(float(two_dp.mean()), 6),
            "rows_by_close_level": buckets,
            "share_of_bars_where_rounding_alone_can_exceed_10bps": round(float((bound > 0.001).mean()), 6),
            "that_share_by_decade": {str(int(k)): float(v) for k, v in by_decade.items()}}


def delisted_check(df: Any, delisted: list[dict[str, Any]], universe: set[str]) -> dict[str, Any]:
    last = df.groupby("symbol")["date"].max().to_dict()
    first = df.groupby("symbol")["date"].min().to_dict()
    by_sym: dict[str, list[date]] = defaultdict(list)
    for r in delisted:
        if r.get("symbol") in universe and str(r.get("exchange", "")).upper() in US_EXCHANGES:
            try:
                by_sym[r["symbol"]].append(date.fromisoformat(str(r["delistedDate"])[:10]))
            except ValueError:
                continue
    before, after = RULE["G5"]["days_before"], RULE["G5"]["days_after"]
    matched, early, past, nodata = [], [], [], []
    for sym, ds in sorted(by_sym.items()):
        if sym not in last:
            nodata.append(sym)
            continue
        lb = last[sym]
        # the delisting record closest to the last bar is the one this history belongs to
        dd = min(ds, key=lambda d: abs((d - lb).days))
        gap = (dd - lb).days
        rec = f"{sym} last bar {lb}, delisted {dd} ({gap:+d} d)"
        if -after <= gap <= before:
            matched.append(rec)
        elif gap > before:
            early.append(rec)
        else:
            past.append(rec + f", first bar {first[sym]}")
    judged = len(matched) + len(early) + len(past)
    share = len(matched) / judged if judged else 0.0
    return {"pass": judged > 0 and share >= RULE["G5"]["min_share"], "universe_symbols_in_delisted_list": len(by_sym),
            "with_bars": judged, "ending_at_delisting": len(matched), "share": round(share, 4),
            "ending_early": len(early), "running_past_delisting": len(past), "no_bars": len(nodata),
            "ending_early_list": early[:MAX_LIST], "running_past_list": past[:MAX_LIST],
            "no_bars_list": nodata[:MAX_LIST]}


def coverage(asked: dict[str, int], universe: list[str], history: list[dict[str, Any]]) -> dict[str, Any]:
    empty = sorted(s for s in universe if asked.get(s, 0) == 0)
    not_requested = sorted(set(universe) - set(asked))
    removed: dict[str, date] = {}
    added: dict[str, date] = {}
    for r in history:
        try:
            d = date.fromisoformat(str(r.get("date"))[:10])
        except ValueError:
            continue
        if r.get("removedTicker"):
            removed[r["removedTicker"]] = max(removed.get(r["removedTicker"], d), d)
        if r.get("addedTicker"):
            added[r["addedTicker"]] = max(added.get(r["addedTicker"], d), d)
    pre2020 = [s for s in empty if s in removed and removed[s] < date(2020, 1, 1)
               and not (s in added and added[s] > removed[s])]
    return {"universe": len(universe), "requested": len(asked), "not_requested": not_requested[:MAX_LIST],
            "with_bars": sum(1 for s in universe if asked.get(s, 0) > 0), "no_bars": len(empty),
            "no_bars_left_sp500_before_2020": len(pre2020),
            "no_bars_other": [s for s in empty if s not in set(pre2020)][:200],
            "no_bars_list": empty}


def preview(view: IngestView, symbols: set[str], out_dir: Path) -> dict[str, Any]:
    """Curate the overlap symbols into a NEW directory and read them back with qe's reader."""
    from backtesting.instrument_resolver import InstrumentResolver
    from backtesting.providers.fmp import PROVIDER_ID
    from backtesting.providers.fmp.curators_prices import make_curator
    from backtesting.providers.promote import write_curated

    from qe.data.lake import OhlcvLake
    from qe.data.panel import load_panel

    try:
        resolver = InstrumentResolver.from_lake(DATA_ROOT)
    except Exception as exc:  # the master is optional for a preview
        print(f"[gate] no instrument resolver ({exc}); instrument_id stays null", file=sys.stderr)
        resolver = None
    view.entries = [e for e in view.entries if json.loads(e.scope_id).get("symbol") in symbols]
    curator = make_curator(resolver)
    files = write_curated(curator, view, out_dir, provider=PROVIDER_ID, build_id="preview")
    lake = OhlcvLake(out_dir)
    sample = sorted(symbols & {"SPY", "TLT", "GLD", "AAPL"})
    fl = lake.resolve_files(sample, date(2024, 1, 1), date(2024, 12, 31), market="US")
    panel = load_panel(fl, date(2024, 1, 1), date(2024, 12, 31), tz="America/New_York")
    return {"dir": str(out_dir), "files": len(files), "rows": sum(f["rows"] for f in files),
            "curator_version": curator.version, "qe_panel_check": {"symbols": list(panel.close.columns),
                                                                "dates": len(panel.close.index)}}


# ── driver ───────────────────────────────────────────────────────────────────
def run(args: argparse.Namespace) -> dict[str, Any]:
    from lake_quality_scan import ROOTS, read_root
    import pandas as pd

    eod_dir = ingest_dir("eod_full", args.ingest_date)
    div_dir = ingest_dir("eod_dividend_adjusted", args.ingest_date)
    eviction.allow_downloads(args.hydrate)
    view = open_view("eod_full", eod_dir)
    print(f"[gate] reading {eod_dir.relative_to(DATA_ROOT)} ({len(view.entries)} responses) …", file=sys.stderr)
    fmp, asked = load_bars(view, ("open", "high", "low", "close", "volume"))
    universe = read_list(UNIVERSES / "us_universe.txt")
    overlap = read_list(UNIVERSES / "us_lake.txt")
    lo, hi = fmp["date"].min(), fmp["date"].max()
    sessions = xnys(lo, hi)
    rep: dict[str, Any] = {
        "generated_utc": datetime.now(UTC).isoformat(timespec="seconds"), "rule": RULE,
        "inputs": {"eod_full": str(eod_dir.relative_to(DATA_ROOT)), "eod_full_gate": gate_report_of(eod_dir),
                   "eod_dividend_adjusted": str(div_dir.relative_to(DATA_ROOT)),
                   "eod_dividend_adjusted_gate": gate_report_of(div_dir),
                   "yahoo_lake": "backtest-data/lake/ohlcv/market=US", "universe": "docs/fmp/evidence/universes/us_universe.txt",
                   "overlap": "docs/fmp/evidence/universes/us_lake.txt"},
        "fmp_span": [str(lo), str(hi)], "fmp_rows": len(fmp), "fmp_symbols_with_bars": int(fmp["symbol"].nunique()),
    }
    print("[gate] integrity, calendar, sessions …", file=sys.stderr)
    rep["G2_integrity"] = integrity(fmp)
    rep["G3_calendar"] = calendar_checks(fmp, sessions)
    clean = fmp[fmp["date"].isin(sessions)]
    rep["G4_missing_sessions"] = missing_sessions(clean, sessions)
    derived, share = derived_sessions(fmp)
    since = date(1990, 1, 2)
    in_x = sorted(d for d in sessions if d >= since and d not in derived)
    in_d = sorted(d for d in derived if d >= since and d not in sessions)
    rep["derived_calendar"] = {"rule": "a date is an observed session when >= 50% of symbols listed then have a bar",
                               "compared_from": str(since), "xnys_sessions_not_observed": len(in_x),
                               "xnys_sessions_not_observed_list": [f"{d} ({share.get(d, 0):.0%})" for d in in_x[:MAX_LIST]],
                               "observed_sessions_not_in_xnys": len(in_d),
                               "observed_not_in_xnys_list": [f"{d} ({share.get(d, 0):.0%})" for d in in_d[:MAX_LIST]]}
    print("[gate] reading the Yahoo US lake …", file=sys.stderr)
    lake, _facts = read_root(DATA_ROOT, ROOTS["us"], hydrate=args.hydrate)
    rep["G1_agreement"] = compare_returns(fmp[fmp["symbol"].isin(overlap)], lake, fmp_col="close", lake_col="close")
    print("[gate] dividend-adjusted comparison …", file=sys.stderr)
    dview = open_view("eod_dividend_adjusted", div_dir)
    div, _ = load_bars(dview, ("adjClose",))
    rep["I1_total_return"] = compare_returns(div, lake, fmp_col="adjClose", lake_col="adj_close")
    rep["I1_total_return"]["note"] = "informational; this root does not store a dividend-adjusted column"
    rep["I2_rounding"] = rounding_profile(clean)
    delisted_dir = ingest_dir("delisted_companies", None)
    delisted = [r for resp in open_view("delisted_companies", delisted_dir).responses() for r in resp.records]
    rep["inputs"]["delisted_companies"] = str(delisted_dir.relative_to(DATA_ROOT))
    rep["G5_delisted"] = delisted_check(clean, delisted, set(universe))
    hist_dir = ingest_dir("sp500_constituent_history", None)
    history = [r for resp in open_view("sp500_constituent_history", hist_dir).responses() for r in resp.records]
    rep["inputs"]["sp500_constituent_history"] = str(hist_dir.relative_to(DATA_ROOT))
    rep["I3_coverage"] = coverage(asked, universe, history)
    rep["I4_date_shift"] = shifted_weeks(fmp)
    from backtesting.providers.fmp.curators_prices import shifted_windows_of

    windows = {sym: shifted_windows_of(g["date"]) for sym, g in fmp.groupby("symbol") if len(g)}
    drop = [any(lo <= d <= hi for lo, hi in windows.get(sym, ())) for sym, d in zip(clean["symbol"], clean["date"],
                                                                                    strict=True)]
    kept = clean[~pd.Series(drop, index=clean.index)]
    rep["I4_date_shift"]["rows_the_curator_leaves_out"] = int(sum(drop))
    per_sym = kept.groupby("symbol").size()
    per_row = row_dict_bytes()
    rep["promote_memory_estimate"] = {
        "rows_after_curation": len(kept), "symbols": int(per_sym.size),
        "files_one_per_symbol_year": int(kept.assign(y=[d.year for d in kept["date"]])
                                         .groupby(["symbol", "y"]).ngroups),
        "measured_bytes_per_row_dict": per_row,
        "estimate_gb_today": round(2 * per_row * len(kept) / 1e9, 1),
        "note": "today's promote keeps the curator's row dicts and a checked copy of each until it writes"}
    gates = ["G1_agreement", "G2_integrity", "G3_calendar", "G4_missing_sessions", "G5_delisted"]
    rep["verdict"] = "PASS" if all(rep[g]["pass"] for g in gates) else "FAIL"
    rep["gates"] = {g: ("PASS" if rep[g]["pass"] else "FAIL") for g in gates}
    if args.preview_dir:
        print("[gate] preview build of the overlap symbols …", file=sys.stderr)
        rep["preview"] = preview(open_view("eod_full", eod_dir), set(overlap), args.preview_dir)
    return rep


def _fmt(x: Any) -> str:
    if isinstance(x, float):
        return f"{x:.4%}" if x < 1 else f"{x:.6g}"
    return str(x)


def render(rep: dict[str, Any]) -> str:
    g1, g2, g3, g4, g5 = (rep[k] for k in ("G1_agreement", "G2_integrity", "G3_calendar", "G4_missing_sessions",
                                            "G5_delisted"))
    i1, i2, i3, dc = rep["I1_total_return"], rep["I2_rounding"], rep["I3_coverage"], rep["derived_calendar"]
    L = ["# E10-S1 — US price gate: FMP `eod_full` as `lake_v2/us-fmp-v1`", "",
         f"Generated {rep['generated_utc']} by `scripts/backtest/fmp_price_gate.py` from "
         f"`{rep['inputs']['eod_full']}`. Raw numbers: `E10-S1-us-price-gate.json`.", "",
         f"**Verdict: {rep['verdict']}** — " + ", ".join(f"{k.split('_')[0]} {v}" for k, v in rep["gates"].items())
         + ". A verdict is a recommendation; a person approves or rejects the dataset in the registry.", "",
         "## The rule (declared before the data landed)", "",
         f"Declared {rep['rule']['declared_utc']}, written into the script before any `eod_full` response existed. "
         "Gating: G1 agreement in returns space with the Yahoo lake on the overlap symbols (>= 99% of returns "
         "within 10 bps per symbol, or >= 99.9% within 10 bps plus the two-decimal rounding bound); G2 integrity; "
         "G3 bars on NYSE-closed days <= 0.01% of rows; G4 missing NYSE sessions <= 0.5% pooled; G5 >= 90% of "
         "delisted universe names end within 10 days before / 3 days after their delisting date. Informational: "
         "I1 total return, I2 rounding, I3 coverage. Full text in the script docstring.", "",
         "## What was read", "",
         f"- FMP rows {rep['fmp_rows']:,}, symbols with bars {rep['fmp_symbols_with_bars']:,}, span "
         f"{rep['fmp_span'][0]} … {rep['fmp_span'][1]}.",
         f"- Ingest gate report (validate): {rep['inputs']['eod_full_gate']}.",
         f"- Dividend-adjusted ingest gate report: {rep['inputs']['eod_dividend_adjusted_gate']}.", "",
         "## G1 — agreement with the Yahoo lake, returns space", "",
         f"Symbols compared {g1['symbols_compared']}, judged {g1['symbols_judged']}: pass strictly "
         f"{g1['symbols_pass_strict']}, pass only on the rounding-aware rule {g1['symbols_pass_only_rounding_aware']}, "
         f"fail {len(g1['symbols_fail'])} {g1['symbols_fail']}. Not judged (< 250 common returns): {g1['symbols_not_judged']}.",
         f"Pooled: {g1['pooled_returns']:,} returns, {_fmt(g1['pooled_within_10bps'])} within 10 bps; "
         f"|difference| quantiles {json.dumps(g1['abs_diff_quantiles'])}.", ""]
    worst = sorted((r for r in g1["per_symbol"] if r.get("judged")), key=lambda r: r["within_10bps"])[:12]
    L += ["| Symbol | Common returns | Within 10 bps | Within 10 bps + rounding | Levels within 0.1% | Worst returns |",
          "|---|---:|---:|---:|---:|---|"]
    L += [f"| {r['symbol']} | {r['common_returns']} | {_fmt(r['within_10bps'])} | {_fmt(r['within_10bps_plus_rounding'])} "
          f"| {_fmt(r['level_within_0_1pct'])} | {'; '.join(r['worst'])} |" for r in worst]
    L += ["", "(The 12 symbols with the lowest strict agreement; all 97 are in the JSON.)", "",
          f"## G2 — integrity: {'PASS' if g2['pass'] else 'FAIL'}", "",
          f"Rows {g2['rows']:,}; duplicate (symbol, date) {g2['duplicate_rows']}; missing OHLC {g2['missing_ohlc_rows']}; "
          f"non-positive {g2['nonpositive_rows']} on {g2['nonpositive_symbols']} symbols; low/high breaks "
          f"{g2['invalid_ohlc_rows']} ({_fmt(g2['invalid_ohlc_share'])}); zero volume {g2['zero_volume_rows']:,}.", ""]
    if g2.get("duplicate_list"):
        kinds = Counter(d["kind"] for d in g2["duplicate_list"])
        L += [f"Duplicate dates: {g2['duplicate_dates']} (symbol, date) pairs on {len(g2['duplicate_symbols'])} symbols "
              f"({', '.join(g2['duplicate_symbols'])}); {kinds.get('conflicting', 0)} conflicting, "
              f"{kinds.get('identical', 0)} identical. The curator (version 3) leaves out every bar of a conflicting "
              "pair and keeps an identical pair once. All of them:", "",
              "| Symbol | Date | Bars | Kind | Closes | Volumes |", "|---|---|---:|---|---|---|"]
        L += [f"| {d['symbol']} | {d['date']} | {d['bars']} | {d['kind']} | {d['closes']} | {d['volumes']} |"
              for d in g2["duplicate_list"]]
        L.append("")
    if g2["nonpositive_examples"]:
        L += ["Non-positive examples: " + "; ".join(g2["nonpositive_examples"][:10]), ""]
    if g2["invalid_ohlc_examples"]:
        L += ["Low/high break examples: " + "; ".join(g2["invalid_ohlc_examples"][:10]), ""]
    L += [f"## G3 — bars on days NYSE was closed: {'PASS' if g3['pass'] else 'FAIL'}", "",
          f"{g3['closed_day_rows']} rows ({_fmt(g3['closed_day_share'])}) on {g3['closed_dates']} dates; weekend rows "
          f"{g3['weekend_rows']}. The curator leaves all of them out.",
          ("Dates: " + ", ".join(g3["closed_dates_list"])) if g3["closed_dates_list"] else "", "",
          f"## G4 — missing NYSE sessions: {'PASS' if g4['pass'] else 'FAIL'}", "",
          f"{g4['missing_symbol_sessions']:,} of {g4['expected_symbol_sessions']:,} expected symbol-sessions "
          f"({_fmt(g4['missing_share'])}). Symbols above 5%: {g4['symbols_above_5pct']} "
          f"{', '.join(g4['symbols_above_5pct_list'][:20])}. Symbols with a run of 20+ missing sessions: "
          f"{g4['symbols_with_a_run_of_20_or_more_missing_sessions']} ({', '.join(g4['long_runs_examples'][:15])}).", "",
          "**Derived calendar.** " + dc["rule"] + f". From {dc['compared_from']}: XNYS sessions not observed "
          f"{dc['xnys_sessions_not_observed']} ({', '.join(dc['xnys_sessions_not_observed_list'][:15])}); observed "
          f"sessions XNYS calls closed {dc['observed_sessions_not_in_xnys']} "
          f"({', '.join(dc['observed_not_in_xnys_list'][:15])}).", "",
          f"## G5 — delisted names: {'PASS' if g5['pass'] else 'FAIL'}", "",
          f"Universe symbols in FMP's delisted list (US exchanges) {g5['universe_symbols_in_delisted_list']}; with bars "
          f"{g5['with_bars']}; last bar within the window {g5['ending_at_delisting']} ({_fmt(g5['share'])}); ending "
          f"early {g5['ending_early']}; running past the delisting date {g5['running_past_delisting']}; no bars "
          f"{g5['no_bars']}.",
          ("Ending early: " + "; ".join(g5["ending_early_list"][:15])) if g5["ending_early_list"] else "",
          ("Running past: " + "; ".join(g5["running_past_list"][:15])) if g5["running_past_list"] else "", "",
          "## I1 — total return (dividend-adjusted), informational", "",
          f"Symbols judged {i1['symbols_judged']}: strict {i1['symbols_pass_strict']}, rounding-aware only "
          f"{i1['symbols_pass_only_rounding_aware']}, below both {len(i1['symbols_fail'])} {i1['symbols_fail'][:20]}. "
          f"Pooled within 10 bps {_fmt(i1['pooled_within_10bps'])}; quantiles {json.dumps(i1['abs_diff_quantiles'])}.", "",
          "## I2 — two-decimal rounding, informational", "",
          f"Closes with at most two decimals: {_fmt(i2['closes_with_at_most_two_decimals'])}. Bars by close level: "
          f"{i2['rows_by_close_level']}. Share of bars where rounding alone can move a daily return by more than "
          f"10 bps: {_fmt(i2['share_of_bars_where_rounding_alone_can_exceed_10bps'])}; by decade "
          f"{i2['that_share_by_decade']}. On the overlap symbols, {_fmt(g1['returns_where_rounding_bound_exceeds_10bps'])} "
          "of compared returns have a rounding bound above 10 bps.", "",
          "## I3 — coverage, informational", "",
          f"Universe {i3['universe']}; requested {i3['requested']}; with bars {i3['with_bars']}; no bars {i3['no_bars']}, "
          f"of which {i3['no_bars_left_sp500_before_2020']} left the S&P 500 before 2020 per FMP's constituent history. "
          f"Other no-bar symbols ({len(i3['no_bars_other'])}): {', '.join(i3['no_bars_other'][:60])}.", ""]
    i4 = rep["I4_date_shift"]
    L += ["## I4 — weeks FMP dates one day early (found after the rule was declared)", "",
          f"{i4['symbol_weeks']:,} symbol-weeks on {i4['symbols']} symbols ({i4['rows']:,} rows) have a Sunday bar and no "
          f"Friday bar: the whole week is dated one day early for that symbol. Weeks with 10 or more such symbols: "
          f"{'; '.join(i4['ranges_by_week_start'])} (week starting Sunday; symbols per week "
          f"{min(i4['symbols_per_listed_week'].values(), default=0)} to {max(i4['symbols_per_listed_week'].values(), default=0)}"
          "). Those are the two emergency daylight-saving periods of 1974 and 1975 (my inference about the cause); in "
          "them about two-thirds of the listed symbols are shifted and the rest are dated correctly. This accounts for "
          f"nearly all of G3's weekend rows. The curator (version 2) leaves out {i4.get('rows_the_curator_leaves_out', 0):,} "
          "bars: a symbol's bars in a window where it has a Sunday bar. It does not move them.", ""]
    pm = rep["promote_memory_estimate"]
    big = pm["estimate_gb_today"] > 8
    L += ["## Promotion at this size", "",
          f"A build would hold {pm['rows_after_curation']:,} rows in {pm['files_one_per_symbol_year']:,} files for "
          f"{pm['symbols']:,} symbols. One curated row dict measures {pm['measured_bytes_per_row_dict']:,} bytes; "
          f"today's `promote` keeps the curator's rows and a checked copy of every file before it writes, about "
          f"{pm['estimate_gb_today']} GB. "
          + ("That is more than half of this machine's 16 GB, so promoting this dataset needs promote to check and "
             "write one file at a time. The curator already returns a lazy mapping built one file at a time; the "
             "promote change is in the shared module and is left to the orchestrator."
             if big else "That fits in memory on this machine; promote can be used as it is."), ""]
    if "preview" in rep:
        p = rep["preview"]
        L += ["## Preview build (overlap symbols, outside the lake)", "",
              f"{p['rows']:,} rows in {p['files']} files at `{p['dir']}`; curator version `{p['curator_version']}`. "
              f"qe's `OhlcvLake` + `load_panel` read it back: {p['qe_panel_check']}.", ""]
    return "\n".join(x for x in L if x is not None) + "\n"


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--ingest-date", help="ingest date of eod_full / eod_dividend_adjusted (default: latest)")
    p.add_argument("--hydrate", action="store_true", help="download iCloud-evicted files first")
    p.add_argument("--preview-dir", type=Path, help="NEW directory for a curated preview of the overlap symbols")
    p.add_argument("--out-md", type=Path, default=EVIDENCE / "E10-S1-us-price-gate.md")
    p.add_argument("--out-json", type=Path, default=EVIDENCE / "E10-S1-us-price-gate.json")
    a = p.parse_args(argv)
    if a.preview_dir is not None:
        resolved = a.preview_dir.resolve()
        if str(resolved).startswith(str((DATA_ROOT / "lake").resolve())) or str(resolved).startswith(
                str((DATA_ROOT / "lake_v2").resolve())):
            p.error("--preview-dir must be outside the lake roots")
    try:
        rep = run(a)
    except eviction.EvictedFilesError as exc:
        print(exc, file=sys.stderr)
        return 1
    a.out_json.write_text(json.dumps(rep, indent=1, default=str) + "\n", encoding="utf-8")
    from lake_quality_scan import keep_findings

    a.out_md.write_text(keep_findings(render(rep), a.out_md), encoding="utf-8")
    print(f"verdict {rep['verdict']}; wrote {a.out_md} and {a.out_json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

