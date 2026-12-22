#!/usr/bin/env python3
"""E10-S2: FMP ``eod-bulk`` closes for NSE (``.NS``) against our NSE lake, per symbol-date.

    python scripts/backtest/fmp_nse_crosscheck.py [--ingest-date YYYY-MM-DD] [--hydrate]
                                                  [--out-md FILE] [--out-json FILE]

Inputs, all read-only:
    * backtest-data/quarantine/fmp/dataset=eod_bulk/ingest_date=<date>/   (one CSV per date)
    * both NSE roots: backtest-data/lake (legacy) and backtest-data/lake_v2/nse-cal-v1
      (corrected), segment EQ, only the year files the bulk dates touch
    * calendar v1 (governance/calendars/nse-session-v1.json) for session status
    * the raw Bhavcopy file of each date (backtest-data/raw/bhavcopy/**), to test where a
      disagreement comes from (LAST_PRICE against CLOSE_PRICE, previous close)

What it reports:
    * per root and per date: FMP ``.NS`` rows, lake rows, matched symbol-dates, symbols only
      one side has, and close agreement under the probe's rule (|fmp / lake - 1| <= 0.1%)
    * the distribution of relative differences
    * session-date corroboration: for each requested date, whether FMP has ``.NS`` rows,
      whether their ``date`` field is the requested date, whether calendar v1 says it is a
      session, and whether FMP's rows simply repeat the previous date (a holiday echo)
    * every disagreement, with a classification:
          fmp_adjusted_for_later_split  FMP/lake equals the product of FMP's own split/bonus
                                factors dated AFTER the bar (bulk history is re-adjusted)
          simple_factor_no_fmp_split_record  FMP/lake is a small fraction (k/n, n and k <= 10, e.g.
                                0.5 or 0.2) but FMP's splits list has no later event for it
          fmp_is_last_price     FMP's close equals the Bhavcopy LAST_PRICE, not CLOSE_PRICE
          fmp_is_prev_close     FMP's close equals our previous close (stale)
          constant_factor       the same FMP/lake ratio on every date for that symbol
                                (an adjustment FMP applied, e.g. RELIANCE in docs/fmp/05)
          unexplained
The standing rule (declared 2026-12-22T16:40Z, before the bulk files landed): a date is
CORROBORATED when at least 99% of matched symbol-dates agree within 0.1%; the cross-check as
a whole is CORROBORATED when every NSE session date in the ingest is. FMP never changes the
lake: this is a report (docs/fmp/07 §5).

The symbol join is exact: ``<SYMBOL>.NS`` is the NSE symbol ``<SYMBOL>``. Symbols that do not
join are counted and listed, never guessed. No network, no key, no lake file is changed.
Needs pandas and pyarrow.
"""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import csv
from datetime import UTC, date, datetime
import io
import json
from pathlib import Path
import sys
from typing import Any

_REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_REPO / "services"))
sys.path.insert(1, str(_REPO))
sys.path.insert(2, str(_REPO / "scripts" / "backtest"))

from backtesting import eviction  # noqa: E402

DATA_ROOT = _REPO / "backtest-data"
EVIDENCE = _REPO / "docs" / "fmp" / "evidence"
TOLERANCE = 0.001
DATE_SHARE = 0.99
DECLARED_UTC = "2026-12-22T16:40:00Z"
EQUAL = 0.0005  # "equals" for the classification: within 0.05%
MAX_LIST = 60


# ── inputs ────────────────────────────────────────────────────────────────────
def bulk_rows(ingest_dir: Path, *, ingest_ref: str) -> tuple[dict[str, list[dict[str, Any]]], dict[str, Any]]:
    """``.NS`` rows by requested date, read through the verified ingest view."""
    from backtesting.providers.fmp import load_fmp_catalog
    from backtesting.providers.validate import IngestView

    view = IngestView(load_fmp_catalog()["eod_bulk"], ingest_dir, ingest_ref=ingest_ref)
    if view.structural_errors():
        raise SystemExit("eod_bulk ingest is damaged: " + "; ".join(f.message for f in view.structural_errors()))
    by_date: dict[str, list[dict[str, Any]]] = {}
    totals: Counter = Counter()
    for resp in view.responses():
        asked = str(resp.params.get("date"))
        ns = [r for r in resp.records if str(r.get("symbol", "")).endswith(".NS")]
        totals["rows"] += len(resp.records)
        totals["ns_rows"] += len(ns)
        totals["bo_rows"] += sum(1 for r in resp.records if str(r.get("symbol", "")).endswith(".BO"))
        by_date[asked] = ns
    return by_date, {"responses": len(view.entries), **totals}


def parse_bulk_ns(records: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    out = {}
    for r in records:
        try:
            close = float(r.get("close"))
        except (TypeError, ValueError):
            close = None
        out[str(r["symbol"])[:-3]] = {"date": str(r.get("date", ""))[:10], "close": close,
                                      "open": _f(r.get("open")), "volume": _f(r.get("volume"))}
    return out


def _f(v: Any) -> float | None:
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def lake_closes(root_key: str, days: list[date], *, hydrate: bool) -> Any:
    """(symbol, date, close, prev_close) for the given dates from one NSE root, EQ segment."""
    from lake_quality_scan import ROOTS, read_root

    spec = ROOTS[root_key]
    years = {d.year for d in days}
    base = DATA_ROOT / spec.lake / "ohlcv" / "market=NSE" / "segment=EQ"
    files = sorted(f for y in years for f in base.glob(f"symbol=*/interval=1d/year={y}/part-*.parquet"))
    df, _facts = read_root(DATA_ROOT, spec, hydrate=hydrate, files=files)
    return df[df["date"].isin(set(days))][["symbol", "date", "close", "prev_close", "open", "volume"]]


def raw_bhavcopy(day: date, *, hydrate: bool) -> dict[str, dict[str, float]] | None:
    """EQ-series LAST_PRICE / CLOSE_PRICE / PREV_CLOSE from the raw file named for ``day``."""
    name = f"sec_bhavdata_full_{day:%d%m%Y}.csv"
    files = sorted((DATA_ROOT / "raw" / "bhavcopy").glob(f"ingest_date=*/{name}"))
    if not files:
        return None
    path = files[-1]
    eviction.require_local([path], download=hydrate, root=DATA_ROOT, download_flag="--hydrate")
    out: dict[str, dict[str, float]] = {}
    reader = csv.DictReader(io.StringIO(path.read_text(encoding="utf-8", errors="replace")))
    for raw in reader:
        row = {k.strip(): (v or "").strip() for k, v in raw.items() if k}
        if row.get("SERIES") != "EQ":
            continue
        try:
            out[row["SYMBOL"]] = {"last": float(row["LAST_PRICE"]), "close": float(row["CLOSE_PRICE"]),
                                  "prev": float(row["PREV_CLOSE"]), "file_date": row.get("DATE1", "")}
        except (KeyError, ValueError):
            continue
    return out


def calendar_status() -> dict[date, tuple[str, bool, str]]:
    from lake_quality_scan import NseCalendar

    return NseCalendar.load().status


# ── comparison ───────────────────────────────────────────────────────────────
def later_splits(*, hydrate: bool) -> dict[str, list[tuple[str, float]]]:
    """FMP's own Indian splits/bonuses (latest ``splits_in`` ingest): symbol -> [(date, price factor)]."""
    from backtesting.providers.fmp import load_fmp_catalog
    from backtesting.providers.validate import IngestView

    base = DATA_ROOT / "quarantine" / "fmp" / "dataset=splits_in"
    found = sorted(base.glob("ingest_date=*")) if base.is_dir() else []
    if not found:
        return {}
    view = IngestView(load_fmp_catalog()["splits_in"], found[-1], ingest_ref=str(found[-1].relative_to(DATA_ROOT)))
    out: dict[str, list[tuple[str, float]]] = defaultdict(list)
    for resp in view.responses():
        for r in resp.records:
            sym = str(r.get("symbol", ""))
            try:
                factor = float(r["denominator"]) / float(r["numerator"])
            except (KeyError, TypeError, ValueError, ZeroDivisionError):
                continue
            if sym.endswith(".NS"):
                out[sym[:-3]].append((str(r.get("date", ""))[:10], factor))
    return dict(out)


def split_factor_after(splits: dict[str, list[tuple[str, float]]], symbol: str, day: str) -> float | None:
    """Product of FMP's split price factors dated after ``day`` (None when there is none)."""
    factors = [f for d, f in splits.get(symbol, []) if d > day]
    if not factors:
        return None
    out = 1.0
    for f in factors:
        out *= f
    return out


def classify(fmp: float, lake: float, prev: float | None, raw: dict[str, float] | None,
             ratio_by_symbol: dict[str, list[float]], symbol: str, later_factor: float | None = None) -> str:
    if later_factor is not None and abs((fmp / lake) / later_factor - 1) <= 0.005:
        return "fmp_adjusted_for_later_split"
    if raw is not None and raw.get("last") and abs(fmp / raw["last"] - 1) <= EQUAL:
        return "fmp_is_last_price"
    if prev and abs(fmp / prev - 1) <= EQUAL:
        return "fmp_is_prev_close"
    ratio = fmp / lake
    if any(abs(ratio * n / k - 1) <= EQUAL for n in range(1, 11) for k in range(1, 11) if n != k):
        return "simple_factor_no_fmp_split_record"
    ratios = ratio_by_symbol.get(symbol, [])
    if len(ratios) >= 3 and max(ratios) / min(ratios) - 1 <= EQUAL and abs(ratios[0] - 1) > TOLERANCE:
        return "constant_factor"
    return "unexplained"


def compare(bulk: dict[str, dict[str, dict[str, Any]]], lake: Any, *, raw_by_date: dict[str, Any],
            calendar: dict[date, tuple[str, bool, str]],
            splits: dict[str, list[tuple[str, float]]] | None = None) -> dict[str, Any]:
    import numpy as np

    lake_by = {(r.symbol, r.date.isoformat()): r for r in lake.itertuples()}
    lake_syms_by_date: dict[str, set[str]] = defaultdict(set)
    for sym, d in lake_by:
        lake_syms_by_date[d].add(sym)
    ratio_by_symbol: dict[str, list[float]] = defaultdict(list)
    matched_rows = []
    for d, rows in sorted(bulk.items()):
        for sym, f in rows.items():
            lk = lake_by.get((sym, d))
            if lk is not None and f["close"] and lk.close:
                ratio_by_symbol[sym].append(f["close"] / lk.close)
                matched_rows.append((d, sym, f, lk))
    per_date, disagreements, diffs = [], [], []
    kinds: Counter = Counter()
    for d in sorted(set(bulk) | set(lake_syms_by_date)):
        rows = bulk.get(d, {})
        lake_syms = lake_syms_by_date.get(d, set())
        m = [x for x in matched_rows if x[0] == d]
        rel = np.array([abs(f["close"] / lk.close - 1) for _d, _s, f, lk in m]) if m else np.array([])
        agree = float((rel <= TOLERANCE).mean()) if len(rel) else None
        st = calendar.get(date.fromisoformat(d))
        dates_in_rows = Counter(f["date"] for f in rows.values())
        per_date.append({
            "date": d, "calendar_v1": f"{st[0]} {'session' if st[1] else 'non-session'} {st[2]}" if st else "outside coverage",
            "fmp_ns_rows": len(rows), "fmp_row_dates": dict(dates_in_rows), "lake_rows": len(lake_syms),
            "matched": len(m), "fmp_only": len(set(rows) - lake_syms), "lake_only": len(lake_syms - set(rows)),
            "agree_within_0_1pct": round(agree, 6) if agree is not None else None,
            "corroborated": bool(agree is not None and agree >= DATE_SHARE)})
        diffs.extend(rel.tolist())
        raw = raw_by_date.get(d)
        for (_d, sym, f, lk), r in zip(m, rel, strict=True):
            if r <= TOLERANCE:
                continue
            raw_row = raw.get(sym) if raw else None
            kind = classify(f["close"], lk.close, lk.prev_close if lk.prev_close == lk.prev_close else None,
                            raw_row, ratio_by_symbol, sym, split_factor_after(splits or {}, sym, d))
            kinds[kind] += 1
            disagreements.append({"symbol": sym, "date": d, "fmp_close": f["close"], "lake_close": lk.close,
                                  "rel_diff": round(float(f["close"] / lk.close - 1), 6),
                                  "lake_prev_close": lk.prev_close,
                                  "raw_last_price": raw_row["last"] if raw_row else None, "kind": kind})
    arr = np.array(diffs)
    q = {p: (round(float(np.quantile(arr, v)), 6) if len(arr) else None)
         for p, v in (("p50", 0.5), ("p90", 0.9), ("p99", 0.99), ("p999", 0.999), ("max", 1.0))}
    buckets = {"<=0.01%": int((arr <= 1e-4).sum()), "0.01-0.1%": int(((arr > 1e-4) & (arr <= 1e-3)).sum()),
               "0.1-1%": int(((arr > 1e-3) & (arr <= 1e-2)).sum()), "1-5%": int(((arr > 1e-2) & (arr <= 5e-2)).sum()),
               ">5%": int((arr > 5e-2).sum())}
    return {"matched": len(arr), "agree_within_0_1pct": round(float((arr <= TOLERANCE).mean()), 6) if len(arr) else None,
            "rel_diff_quantiles": q, "rel_diff_buckets": buckets, "per_date": per_date,
            "disagreements": len(disagreements), "disagreement_kinds": dict(kinds),
            "disagreement_list": sorted(disagreements, key=lambda x: -abs(x["rel_diff"]))}


def session_corroboration(bulk_raw: dict[str, list[dict[str, Any]]],
                          calendar: dict[date, tuple[str, bool, str]]) -> list[dict[str, Any]]:
    """Per requested date: does FMP have .NS rows, dated as asked, and are they a repeat of the previous date?"""
    out, prev = [], None
    for d in sorted(bulk_raw):
        rows = parse_bulk_ns(bulk_raw[d])
        st = calendar.get(date.fromisoformat(d))
        same = None
        if prev is not None and rows:
            common = [s for s in rows if s in prev and rows[s]["close"] is not None]
            if common:
                same = round(sum(1 for s in common if rows[s]["close"] == prev[s]["close"]
                                 and rows[s]["volume"] == prev[s]["volume"]) / len(common), 4)
        dated = Counter(r["date"] for r in rows.values())
        out.append({"date": d, "weekday": date.fromisoformat(d).strftime("%a"),
                    "calendar_v1": (f"{st[0]} {'session' if st[1] else 'non-session'}" if st else "outside coverage"),
                    "fmp_ns_rows": len(rows), "rows_dated_as_requested": dated.get(d, 0),
                    "other_dates_in_rows": {k: v for k, v in dated.items() if k != d},
                    "share_identical_to_previous_date": same,
                    "fmp_says_session": len(rows) > 0 and dated.get(d, 0) > 0 and (same is None or same < 0.5)})
        prev = rows if rows else prev
    for row in out:
        cal_session = row["calendar_v1"].startswith("CONFIRMED session")
        cal_closed = row["calendar_v1"].startswith("CONFIRMED non-session")
        row["agreement"] = ("agree" if (cal_session and row["fmp_says_session"]) or (cal_closed and not row["fmp_says_session"])
                            else "calendar uncertain" if not (cal_session or cal_closed) else "DISAGREE")
    return out


def run(args: argparse.Namespace) -> dict[str, Any]:
    base = DATA_ROOT / "quarantine" / "fmp" / "dataset=eod_bulk"
    if args.ingest_date:
        ingest = base / f"ingest_date={args.ingest_date}"
    else:
        found = sorted(base.glob("ingest_date=*")) if base.is_dir() else []
        if not found:
            raise SystemExit(f"no eod_bulk ingest under {base}")
        ingest = found[-1]
    eviction.allow_downloads(args.hydrate)
    raw_bulk, totals = bulk_rows(ingest, ingest_ref=str(ingest.relative_to(DATA_ROOT)))
    bulk = {d: parse_bulk_ns(rows) for d, rows in raw_bulk.items()}
    days = sorted(date.fromisoformat(d) for d in bulk)
    cal = calendar_status()
    raw_by_date = {}
    for d in days:
        raw_by_date[d.isoformat()] = raw_bhavcopy(d, hydrate=args.hydrate)
    rep: dict[str, Any] = {
        "generated_utc": datetime.now(UTC).isoformat(timespec="seconds"),
        "rule": {"declared_utc": DECLARED_UTC, "tolerance": TOLERANCE, "date_share": DATE_SHARE,
                 "text": "a date is CORROBORATED when >= 99% of matched symbol-dates agree within 0.1%; the "
                         "cross-check is CORROBORATED when every NSE session date in the ingest is"},
        "inputs": {"eod_bulk": str(ingest.relative_to(DATA_ROOT)), "dates": [d.isoformat() for d in days],
                   **totals, "raw_bhavcopy_found": sum(1 for v in raw_by_date.values() if v is not None)},
        "sessions": session_corroboration(raw_bulk, cal), "roots": {}}
    lakes = {key: lake_closes(key, days, hydrate=args.hydrate) for key in ("legacy", "corrected")}
    splits = later_splits(hydrate=args.hydrate)
    rep["inputs"]["fmp_splits_in_symbols"] = len(splits)
    for key, lake in lakes.items():
        res = compare(bulk, lake, raw_by_date=raw_by_date, calendar=cal, splits=splits)
        adj = [x for x in res["disagreement_list"]
               if x["kind"] not in ("fmp_adjusted_for_later_split", "simple_factor_no_fmp_split_record")]
        res["matched_excluding_later_split_adjustment"] = res["matched"] - (len(res["disagreement_list"]) - len(adj))
        res["agree_within_0_1pct_excluding_later_split_adjustment"] = (
            round(1 - len(adj) / res["matched_excluding_later_split_adjustment"], 6)
            if res["matched_excluding_later_split_adjustment"] else None)
        sess = [p for p in res["per_date"] if p["calendar_v1"].startswith("CONFIRMED session")]
        res["verdict"] = "CORROBORATED" if sess and all(p["corroborated"] for p in sess) else "DISAGREES"
        rep["roots"][key] = res
    fmp_syms = set().union(*(set(v) for v in bulk.values())) if bulk else set()
    lake_syms = set(lakes["corrected"]["symbol"])
    rep["symbol_join"] = {"fmp_ns_symbols": len(fmp_syms), "lake_symbols_on_these_dates": len(lake_syms),
                          "joined": len(fmp_syms & lake_syms),
                          "fmp_only": sorted(fmp_syms - lake_syms)[:200], "fmp_only_count": len(fmp_syms - lake_syms),
                          "lake_only": sorted(lake_syms - fmp_syms)[:200], "lake_only_count": len(lake_syms - fmp_syms)}
    rep["verdict"] = rep["roots"]["corrected"]["verdict"]
    # the E14-S2 contract: one flat list of disagreements
    rep["disagreements"] = [{"symbol": x["symbol"], "date": x["date"], "kind": x["kind"], "fmp": x["fmp_close"],
                             "ours": x["lake_close"], "root": "corrected", "rel_diff": x["rel_diff"]}
                            for x in rep["roots"]["corrected"]["disagreement_list"]]
    return rep


def render(rep: dict[str, Any]) -> str:
    L = ["# E10-S2 — FMP `eod-bulk` (.NS) against our NSE lake", "",
         f"Generated {rep['generated_utc']} by `scripts/backtest/fmp_nse_crosscheck.py` from `{rep['inputs']['eod_bulk']}`. "
         "Raw numbers and the full disagreement list: `E10-S2-nse-eod-crosscheck.json`.", "",
         f"**Verdict: {rep['verdict']}** (rule declared {rep['rule']['declared_utc']}, before the bulk files landed: "
         f"{rep['rule']['text']}). FMP never changes the lake; this is a report.", "",
         f"Dates requested {len(rep['inputs']['dates'])} ({rep['inputs']['dates'][0]} … {rep['inputs']['dates'][-1]}); "
         f"bulk rows {rep['inputs'].get('rows', 0):,}, of which `.NS` {rep['inputs'].get('ns_rows', 0):,} and `.BO` "
         f"{rep['inputs'].get('bo_rows', 0):,}. Raw Bhavcopy files found for {rep['inputs']['raw_bhavcopy_found']} dates.", "",
         "## Session-date corroboration", "",
         "| Date | Day | Calendar v1 | FMP .NS rows | Dated as asked | Same as previous date | Agreement |",
         "|---|---|---|---:|---:|---:|---|"]
    for s in rep["sessions"]:
        L.append(f"| {s['date']} | {s['weekday']} | {s['calendar_v1']} | {s['fmp_ns_rows']} | {s['rows_dated_as_requested']} "
                 f"| {s['share_identical_to_previous_date']} | {s['agreement']} |")
    j = rep["symbol_join"]
    L += ["", "## Symbol join", "",
          f"FMP `.NS` symbols {j['fmp_ns_symbols']}; lake symbols on these dates {j['lake_symbols_on_these_dates']}; joined "
          f"exactly {j['joined']}. FMP-only {j['fmp_only_count']} (e.g. {', '.join(j['fmp_only'][:25])}); lake-only "
          f"{j['lake_only_count']} (e.g. {', '.join(j['lake_only'][:25])}).", ""]
    for key, r in rep["roots"].items():
        L += [f"## Closes — {key} root: {r['verdict']}", "",
              f"Matched symbol-dates {r['matched']:,}; within 0.1%: {r['agree_within_0_1pct']}. Relative difference "
              f"quantiles {json.dumps(r['rel_diff_quantiles'])}; buckets {json.dumps(r['rel_diff_buckets'])}. "
              f"Disagreements {r['disagreements']} by kind {json.dumps(r['disagreement_kinds'])}. Leaving out the "
              f"bars FMP re-adjusted for a split (named or a simple factor): {r.get('agree_within_0_1pct_excluding_later_split_adjustment')} "
              f"within 0.1% of {r.get('matched_excluding_later_split_adjustment')}.", "",
              "| Date | Calendar v1 | FMP .NS | Lake | Matched | FMP only | Lake only | Within 0.1% | Corroborated |",
              "|---|---|---:|---:|---:|---:|---:|---:|---|"]
        for p in r["per_date"]:
            L.append(f"| {p['date']} | {p['calendar_v1']} | {p['fmp_ns_rows']} | {p['lake_rows']} | {p['matched']} | "
                     f"{p['fmp_only']} | {p['lake_only']} | {p['agree_within_0_1pct']} | {p['corroborated']} |")
        L.append("")
    dl = rep["roots"]["corrected"]["disagreement_list"]
    L += ["## Largest disagreements (corrected root)", "",
          "| Symbol | Date | FMP close | Lake close | Diff | Lake prev close | Raw LAST_PRICE | Kind |",
          "|---|---|---:|---:|---:|---:|---:|---|"]
    L += [f"| {x['symbol']} | {x['date']} | {x['fmp_close']} | {x['lake_close']} | {x['rel_diff']:+.4%} | "
          f"{x['lake_prev_close']} | {x['raw_last_price']} | {x['kind']} |" for x in dl[:MAX_LIST]]
    L += ["", f"({len(dl)} in all; the JSON has every one.)", ""]
    return "\n".join(L) + "\n"


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--ingest-date")
    p.add_argument("--hydrate", action="store_true", help="download iCloud-evicted files first")
    p.add_argument("--out-md", type=Path, default=EVIDENCE / "E10-S2-nse-eod-crosscheck.md")
    p.add_argument("--out-json", type=Path, default=EVIDENCE / "E10-S2-nse-eod-crosscheck.json")
    a = p.parse_args(argv)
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
