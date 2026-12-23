#!/usr/bin/env python3
"""E03-S2: evidence on calendar v1's uncertain dates and on the dates where FMP and our NSE
closes disagree. Writes a report; proposes; changes nothing.

    python scripts/backtest/nse_calendar_investigation.py [--hydrate] [--out-md FILE] [--out-json FILE]

Evidence gathered for every date calendar v1 marks UNKNOWN or UNVERIFIED, plus the dates the
FMP probe flagged (docs/fmp/05 §4):

    nse_file      the raw Bhavcopy file requested for that date: present or absent, and the
                  date printed inside it (DATE1). A file printed with an EARLIER date is a
                  stale (holiday) file; a file requested for a later date but printed with
                  THIS date is NSE's own record of a session on this date (calendar v1 kept
                  those in quarantine as SPECIAL_SESSION_EVIDENCE_IN_QUARANTINE)
    lake rows     rows the legacy and corrected NSE roots hold for the date
    xbom          BSE session per exchange_calendars XBOM (corroborating only, as in v1)
    fmp           bars in the FMP probe's non-split-adjusted series for 7 NSE names, and
                  whether their closes differ from the previous bar (a fresh bar, not an echo);
                  FMP's ^NSEI bar is shown but not counted (FMP's index has bars on holidays)
    eod_bulk      when the E10-S2 report exists, its session corroboration for 2026 dates

The mismatch dates: for each of the 7 probe names, FMP's close against the corrected lake on
every common date, after dividing out FMP's own constant adjustment factor (the median ratio
over the surrounding 21 common dates; RELIANCE carries 0.914 and 0.923 regimes). For every
date where more than one name disagrees by more than 0.1%, the raw Bhavcopy CLOSE_PRICE,
LAST_PRICE and the next special session's close are tested as explanations.

Reads: governance/calendars/nse-session-v1.json, lake_v2/nse-cal-v1/_calendar/quarantine.jsonl,
backtest-data/raw/bhavcopy/**, both NSE roots, backtest-data/raw/fmp_probe/**, and
docs/fmp/evidence/E10-S2-nse-eod-crosscheck.json if present. Writes the two report files only.
No network, no key. Evicted raw or lake files stop the run with a list; --hydrate downloads them.
"""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import csv
from datetime import UTC, date, datetime, timedelta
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
PROBE = DATA_ROOT / "raw" / "fmp_probe" / "ingest=20261221T051723Z"
QUARANTINE = DATA_ROOT / "lake_v2" / "nse-cal-v1" / "_calendar" / "quarantine.jsonl"
TOL = 0.001
EQUAL = 0.0005
MUHURAT_VOLUME_SHARE = 0.35  # a session trading under 35% of the median EQ volume is a short (special) session


# ── inputs ────────────────────────────────────────────────────────────────────
def probe_series() -> tuple[dict[str, dict[str, dict]], dict[str, dict]]:
    """FMP probe: non-split-adjusted series for the .NS names, and ^NSEI from ``full``."""
    names: dict[str, dict[str, dict]] = {}
    index: dict[str, dict] = {}
    for line in (PROBE / "_manifest.jsonl").read_text(encoding="utf-8").splitlines():
        r = json.loads(line)
        sym, path = str(r.get("symbol", "")), r.get("path")
        if path == "historical-price-eod/non-split-adjusted" and sym.endswith(".NS"):
            names[sym[:-3]] = {x["date"]: x for x in json.loads((PROBE / r["body_file"]).read_text())}
        if path == "historical-price-eod/full" and sym == "^NSEI":
            index = {x["date"]: x for x in json.loads((PROBE / r["body_file"]).read_text())}
    return names, index


def raw_files() -> dict[str, Path]:
    """Requested date (ISO) -> the newest raw Bhavcopy file named for it."""
    out: dict[str, Path] = {}
    for f in sorted((DATA_ROOT / "raw" / "bhavcopy").glob("ingest_date=*/sec_bhavdata_full_*.csv")):
        stem = f.stem.rsplit("_", 1)[-1]
        try:
            d = datetime.strptime(stem, "%d%m%Y").date()
        except ValueError:
            continue
        out[d.isoformat()] = f
    return out


def read_raw(path: Path, *, hydrate: bool) -> dict[str, dict[str, str]]:
    eviction.require_local([path], download=hydrate, root=DATA_ROOT, download_flag="--hydrate")
    out = {}
    for raw in csv.DictReader(io.StringIO(path.read_text(encoding="utf-8", errors="replace"))):
        row = {k.strip(): (v or "").strip() for k, v in raw.items() if k}
        if row.get("SERIES") == "EQ":
            out[row["SYMBOL"]] = row
    return out


def file_date(rows: dict[str, dict[str, str]]) -> str | None:
    dates = Counter(r.get("DATE1", "") for r in rows.values())
    if not dates:
        return None
    try:
        return datetime.strptime(dates.most_common(1)[0][0], "%d-%b-%Y").date().isoformat()
    except ValueError:
        return None


def lake_rows_by_date(root: str, years: set[int], *, hydrate: bool) -> Counter:
    import pyarrow.parquet as pq

    base = DATA_ROOT / root / "ohlcv" / "market=NSE" / "segment=EQ"
    files = sorted(f for y in years for f in base.glob(f"symbol=*/interval=1d/year={y}/part-*.parquet"))
    eviction.require_local(files, download=hydrate, root=DATA_ROOT, download_flag="--hydrate", timeout_s=3600)
    counts: Counter = Counter()
    for f in files:
        ts = pq.ParquetFile(f).read(columns=["timestamp"]).column(0).to_pandas()
        counts.update(ts.dt.tz_convert("Asia/Kolkata").dt.date.astype(str).tolist())
    return counts


def prev_close_breaks(years: set[int], *, hydrate: bool) -> dict[str, float]:
    """Per date in the corrected root: share of symbols whose exchange PREV_CLOSE differs by more
    than 0.5% from the close of their previous bar in the lake. A high share means NSE saw a
    session between the two lake dates that the lake does not hold (calendar v1's own method)."""
    import pandas as pd
    import pyarrow.parquet as pq

    base = DATA_ROOT / "lake_v2" / "nse-cal-v1" / "ohlcv" / "market=NSE" / "segment=EQ"
    files = sorted(f for y in years for f in base.glob(f"symbol=*/interval=1d/year={y}/part-*.parquet"))
    eviction.require_local(files, download=hydrate, root=DATA_ROOT, download_flag="--hydrate", timeout_s=3600)
    frames = [pq.ParquetFile(f).read(columns=["timestamp", "symbol", "close", "prev_close"]).to_pandas() for f in files]
    df = pd.concat(frames, ignore_index=True)
    df["date"] = df["timestamp"].dt.tz_convert("Asia/Kolkata").dt.date.astype(str)
    df = df.sort_values(["symbol", "date"])
    df["lake_prev"] = df.groupby("symbol")["close"].shift(1)
    df = df[df["lake_prev"].notna() & df["prev_close"].notna() & (df["lake_prev"] > 0)]
    df["brk"] = (df["prev_close"] / df["lake_prev"] - 1).abs() > 0.005
    return {d: round(float(v), 4) for d, v in df.groupby("date")["brk"].mean().items()}


def lake_closes(symbols: list[str], *, hydrate: bool) -> dict[str, dict[str, float]]:
    import pyarrow.parquet as pq

    out: dict[str, dict[str, float]] = {}
    base = DATA_ROOT / "lake_v2" / "nse-cal-v1" / "ohlcv" / "market=NSE" / "segment=EQ"
    for s in symbols:
        files = sorted(base.glob(f"symbol={s}/interval=1d/year=*/part-*.parquet"))
        eviction.require_local(files, download=hydrate, root=DATA_ROOT, download_flag="--hydrate")
        series: dict[str, float] = {}
        for f in files:
            t = pq.ParquetFile(f).read(columns=["timestamp", "close"]).to_pandas()
            for ts, c in zip(t["timestamp"].dt.tz_convert("Asia/Kolkata").dt.date.astype(str), t["close"], strict=True):
                series[ts] = float(c)
        out[s] = series
    return out


# ── analysis ─────────────────────────────────────────────────────────────────
def fmp_evidence(day: str, names: dict[str, dict[str, dict]], index: dict[str, dict]) -> dict[str, Any]:
    have, fresh = [], []
    for sym, series in names.items():
        bar = series.get(day)
        if bar is None:
            continue
        have.append(sym)
        earlier = [d for d in series if d < day]
        prev = series[max(earlier)] if earlier else None
        if prev is None or bar["adjClose"] != prev["adjClose"] or bar["volume"] != prev["volume"]:
            fresh.append(sym)
    return {"fmp_names_with_bar": len(have), "fmp_names_fresh": len(fresh), "fmp_names": len(names),
            "fmp_index_bar": day in index}


def classify(day: date, ev: dict[str, Any]) -> tuple[str, str, str]:
    """(proposed status, proposed session type, reason) from the evidence of one date."""
    nse_self = ev["nse_file_dated_this_day"]
    fmp_fresh = ev["fmp_names_fresh"] >= 4
    fmp_none = ev["fmp_names_with_bar"] == 0
    weekend = day.weekday() >= 5
    if nse_self:
        kind = "SPECIAL" if (weekend or ev.get("short_session")) else "REGULAR"
        return "CONFIRMED", kind, "NSE_FILE_SELF_DATED_UNDER_ANOTHER_REQUEST" + ("_FMP_CORROBORATED" if fmp_fresh else "")
    if ev["nse_file"] == "stale" and fmp_none and not ev["xbom_session"]:
        return "CONFIRMED", "HOLIDAY", "HOLIDAY_STALE_FILE_FMP_NO_BARS_XBOM_CLOSED"
    if ev["nse_file"] == "absent" and fmp_none and not ev["xbom_session"] and not weekend:
        return "CONFIRMED", "HOLIDAY", "HOLIDAY_NO_FILE_FMP_NO_BARS_XBOM_CLOSED"
    if weekend and fmp_none:
        return "CONFIRMED", "HOLIDAY", "WEEKEND_NO_FILE_FMP_NO_BARS"
    if fmp_fresh and (ev.get("next_session_prev_close_break_share") or 0) >= 0.5:
        # NSE's own PREV_CLOSE says a session happened before the next lake date; FMP says on which day
        return "CONFIRMED", "SPECIAL" if weekend else "REGULAR", \
            "CONTINUITY_BREAK_LOCATED_BY_FMP" + ("_XBOM_SESSION" if ev["xbom_session"] else "")
    if fmp_fresh:
        return "UNVERIFIED", "SPECIAL" if weekend else "REGULAR", "SESSION_EVIDENCE_FMP_ONLY"
    return "UNKNOWN", "HOLIDAY", "INSUFFICIENT_EVIDENCE"


def uncertain_dates(*, hydrate: bool) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    from lake_quality_scan import NseCalendar, exchange_sessions

    cal = NseCalendar.load()
    names, index = probe_series()
    files = raw_files()
    quarantine = [json.loads(line) for line in QUARANTINE.read_text(encoding="utf-8").splitlines() if line.strip()]
    # NSE's own record of a session filed under another requested date (stale-file quarantine)
    self_dated_elsewhere: dict[str, str] = {}
    for q in quarantine:
        for sd in q.get("source_dates", []):
            self_dated_elsewhere.setdefault(sd, q["requested_date"])
    xbom = exchange_sessions("XBOM", cal.coverage[0], cal.coverage[1]) or set()
    days = sorted(cal.uncertain())
    years = {d.year for d in days}
    legacy = lake_rows_by_date("lake", years, hydrate=hydrate)
    corrected = lake_rows_by_date("lake_v2/nse-cal-v1", years, hydrate=hydrate)
    median_rows = sorted(corrected.values())[len(corrected) // 2] if corrected else 0
    breaks = prev_close_breaks(years | {y + 1 for y in years}, hydrate=hydrate)
    sessions = sorted(cal.sessions())
    rows = []
    for d in days:
        iso = d.isoformat()
        st, _sess, reason = cal.status[d]
        f = files.get(iso)
        printed = file_date(read_raw(f, hydrate=hydrate)) if f else None
        nse_file = "absent" if f is None else ("self-dated" if printed == iso else f"stale (printed {printed})")
        ev: dict[str, Any] = {"date": iso, "weekday": d.strftime("%a"), "v1_status": st, "v1_reason": reason,
                              "nse_file": "absent" if f is None else ("self" if printed == iso else "stale"),
                              "nse_file_detail": nse_file,
                              "nse_file_dated_this_day": iso in self_dated_elsewhere,
                              "nse_self_dated_file_requested_as": self_dated_elsewhere.get(iso),
                              "xbom_session": d in xbom, "legacy_rows": legacy.get(iso, 0),
                              "corrected_rows": corrected.get(iso, 0)}
        if ev["nse_file_dated_this_day"]:
            raw = read_raw(files[self_dated_elsewhere[iso]], hydrate=hydrate)
            ev["nse_self_dated_file_eq_rows"] = len(raw)
            vol = sum(float(r.get("TTL_TRD_QNTY") or 0) for r in raw.values())
            ev["nse_self_dated_file_volume"] = vol
        nxt = next((x for x in sessions if x > d), None)
        ev["next_confirmed_session"] = nxt.isoformat() if nxt else None
        ev["next_session_prev_close_break_share"] = breaks.get(nxt.isoformat()) if nxt else None
        ev |= fmp_evidence(iso, names, index)
        rows.append(ev)
    # short sessions (muhurat): volume far below a normal day
    vols = [r["nse_self_dated_file_volume"] for r in rows if r.get("nse_self_dated_file_volume")]
    typical = typical_volume(files, hydrate=hydrate)
    for r in rows:
        if r.get("nse_self_dated_file_volume"):
            r["short_session"] = bool(typical and r["nse_self_dated_file_volume"] < MUHURAT_VOLUME_SHARE * typical)
        status, kind, why = classify(date.fromisoformat(r["date"]), r)
        r["proposed_status"], r["proposed_session_type"], r["proposed_reason"] = status, kind, why
    meta = {"median_corrected_rows_per_date": median_rows, "typical_eq_volume": typical,
            "self_dated_volumes": vols, "xbom_coverage": [str(min(xbom)) if xbom else None, str(max(xbom)) if xbom else None]}
    return rows, meta


def typical_volume(files: dict[str, Path], *, hydrate: bool) -> float | None:
    """Median total EQ volume over a few ordinary sessions (used to tell a muhurat session apart)."""
    sample = [d for d in ("2024-07-12", "2024-07-16", "2021-02-23", "2019-10-24") if d in files]
    vols = []
    for d in sample:
        raw = read_raw(files[d], hydrate=hydrate)
        vols.append(sum(float(r.get("TTL_TRD_QNTY") or 0) for r in raw.values()))
    return sorted(vols)[len(vols) // 2] if vols else None


def short_confirmed_sessions(*, hydrate: bool) -> list[dict[str, Any]]:
    """CONFIRMED sessions that FMP lacks for most probe names: are they short (muhurat) sessions?"""
    from lake_quality_scan import NseCalendar

    cal = NseCalendar.load()
    names, _ = probe_series()
    files = raw_files()
    typical = typical_volume(files, hydrate=hydrate)
    out = []
    lo = date(2019, 8, 23)
    for d in sorted(cal.sessions()):
        iso = d.isoformat()
        missing = [s for s, series in names.items() if iso not in series and any(k < iso for k in series)
                   and any(k > iso for k in series)]
        if len(missing) < 4 or d < lo or iso not in files:
            continue
        raw = read_raw(files[iso], hydrate=hydrate)
        vol = sum(float(r.get("TTL_TRD_QNTY") or 0) for r in raw.values())
        out.append({"date": iso, "weekday": d.strftime("%a"), "fmp_names_missing": len(missing),
                    "eq_rows": len(raw), "eq_volume": vol,
                    "volume_vs_typical": round(vol / typical, 3) if typical else None,
                    "short_session": bool(typical and vol < MUHURAT_VOLUME_SHARE * typical),
                    "v1_session_type": "REGULAR"})
    return out


def mismatch_dates(*, hydrate: bool) -> dict[str, Any]:
    names, _ = probe_series()
    lake = lake_closes(sorted(names), hydrate=hydrate)
    files = raw_files()
    per_date: dict[str, list[dict[str, Any]]] = defaultdict(list)
    compared = 0
    for sym, series in names.items():
        common = sorted(d for d in series if d in lake.get(sym, {}))
        ratios = [series[d]["adjClose"] / lake[sym][d] for d in common]
        for i, d in enumerate(common):
            window = sorted(ratios[max(0, i - 10): i + 11])
            factor = window[len(window) // 2]
            dev = ratios[i] / factor - 1
            compared += 1
            if abs(dev) > TOL:
                per_date[d].append({"symbol": sym, "fmp": series[d]["adjClose"], "lake": lake[sym][d],
                                    "factor": round(factor, 5), "dev": round(dev, 5)})
    shared = {d: v for d, v in per_date.items() if len(v) >= 2}
    explained = []
    for d, items in sorted(per_date.items()):
        raw = read_raw(files[d], hydrate=hydrate) if d in files else {}
        nxt = next_special_close(d, files, hydrate=hydrate)
        kinds = Counter()
        for it in items:
            r = raw.get(it["symbol"])
            target = it["fmp"] / it["factor"]
            it["raw_close"] = float(r["CLOSE_PRICE"]) if r else None
            it["raw_last"] = float(r["LAST_PRICE"]) if r else None
            it["next_special_close"] = nxt.get(it["symbol"]) if nxt else None
            if it["raw_last"] and abs(target / it["raw_last"] - 1) <= EQUAL:
                it["kind"] = "fmp_is_last_price"
            elif it["next_special_close"] and abs(target / it["next_special_close"] - 1) <= EQUAL:
                it["kind"] = "fmp_is_next_special_session_close"
            elif it["raw_close"] and abs(it["lake"] / it["raw_close"] - 1) <= EQUAL:
                it["kind"] = "lake_equals_official_close_fmp_differs"
            else:
                it["kind"] = "unexplained"
            kinds[it["kind"]] += 1
        explained.append({"date": d, "names": len(items), "shared": len(items) >= 2, "kinds": dict(kinds),
                          "items": items})
    singles = sum(1 for v in per_date.values() if len(v) == 1)
    return {"names": sorted(names), "symbol_dates_compared": compared,
            "symbol_dates_off_after_factor": sum(len(v) for v in per_date.values()),
            "dates_with_two_or_more_names_off": len(shared), "dates_with_one_name_off": singles,
            "dates": explained}


def next_special_close(day: str, files: dict[str, Path], *, hydrate: bool) -> dict[str, float] | None:
    """Closes from the first raw file printed with a later date within 3 days whose printed date was
    not requested (a special session filed under another request), if any."""
    d0 = date.fromisoformat(day)
    for k in range(1, 4):
        cand = (d0 + timedelta(days=k)).isoformat()
        if cand in files:
            continue  # requested normally; not a special session
        for later in range(1, 4):
            req = (d0 + timedelta(days=k + later)).isoformat()
            if req in files:
                raw = read_raw(files[req], hydrate=hydrate)
                if file_date(raw) == cand:
                    return {s: float(r["CLOSE_PRICE"]) for s, r in raw.items()}
    return None


# ── report ───────────────────────────────────────────────────────────────────
def render(rep: dict[str, Any]) -> str:
    rows = rep["uncertain_dates"]
    changes = [r for r in rows if r["proposed_status"] != r["v1_status"]]
    L = ["# E03-S2 — Calendar v1's uncertain dates and the shared FMP mismatch dates", "",
         f"Generated {rep['generated_utc']} by `scripts/backtest/nse_calendar_investigation.py`. Raw numbers: "
         "`E03-S2-calendar-investigation.json`. This is evidence and a proposal; no calendar, ledger or lake file "
         "was changed.", "",
         "## Uncertain dates in calendar v1", "",
         f"{len(rows)} dates (UNKNOWN or UNVERIFIED). Evidence per date: the raw NSE file requested for it and the date "
         "printed inside, any NSE file printed with this date but filed under a later request, BSE (XBOM) session, rows "
         "in each lake root, FMP bars for 7 NSE names (fresh = close or volume differs from FMP's previous bar) and "
         "FMP's ^NSEI bar (shown, not counted).", "",
         "| Date | Day | v1 | NSE file for this date | NSE file printed with this date | XBOM | Legacy rows | "
         "Corrected rows | Next session PREV_CLOSE breaks | FMP names (fresh) | FMP ^NSEI | Proposed v2 |",
         "|---|---|---|---|---|---|---:|---:|---:|---|---|---|"]
    for r in rows:
        own = f"yes (filed as {r['nse_self_dated_file_requested_as']}, {r.get('nse_self_dated_file_eq_rows')} EQ rows" + \
              (", short session" if r.get("short_session") else "") + ")" if r["nse_file_dated_this_day"] else "no"
        L.append(f"| {r['date']} | {r['weekday']} | {r['v1_status']} {r['v1_reason']} | {r['nse_file_detail']} | {own} | "
                 f"{'session' if r['xbom_session'] else 'closed'} | {r['legacy_rows']} | {r['corrected_rows']} | "
                 f"{r['next_session_prev_close_break_share']} ({r['next_confirmed_session']}) | "
                 f"{r['fmp_names_with_bar']}/{r['fmp_names']} ({r['fmp_names_fresh']}) | "
                 f"{'bar' if r['fmp_index_bar'] else '-'} | {r['proposed_status']} {r['proposed_session_type']} |")
    L += ["", f"Proposed changes: {len(changes)} of {len(rows)} dates. Reasons: "
          + json.dumps(Counter(r["proposed_reason"] for r in changes)), ""]
    sc = rep["short_sessions_fmp_lacks"]
    L += ["## CONFIRMED sessions FMP lacks", "",
          "| Date | Day | FMP names missing | EQ rows | EQ volume vs a typical day | Short (muhurat) session | v1 type |",
          "|---|---|---:|---:|---:|---|---|"]
    L += [f"| {s['date']} | {s['weekday']} | {s['fmp_names_missing']} | {s['eq_rows']} | {s['volume_vs_typical']} | "
          f"{s['short_session']} | {s['v1_session_type']} |" for s in sc]
    mm = rep["mismatch_dates"]
    L += ["", "## Shared mismatch dates (FMP close against the corrected lake)", "",
          f"{mm['symbol_dates_compared']:,} symbol-dates compared for {', '.join(mm['names'])} after dividing out FMP's own "
          f"local adjustment factor; {mm['symbol_dates_off_after_factor']} differ by more than 0.1%. Dates where two or "
          f"more names differ: {mm['dates_with_two_or_more_names_off']}; dates with a single name: "
          f"{mm['dates_with_one_name_off']}.", "",
          "| Date | Names off | Explanation found | Detail |", "|---|---:|---|---|"]
    L += [f"| {d['date']} | {d['names']} | {json.dumps(d['kinds'])} | "
          + "; ".join(f"{i['symbol']} FMP {i['fmp']} lake {i['lake']} raw LAST {i['raw_last']}" for i in d["items"]) + " |"
          for d in mm["dates"]]
    L.append("")
    return "\n".join(L) + "\n"


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--hydrate", action="store_true")
    p.add_argument("--out-md", type=Path, default=EVIDENCE / "E03-S2-calendar-investigation-data.md")
    p.add_argument("--out-json", type=Path, default=EVIDENCE / "E03-S2-calendar-investigation.json")
    a = p.parse_args(argv)
    eviction.allow_downloads(a.hydrate)
    try:
        rows, meta = uncertain_dates(hydrate=a.hydrate)
        rep = {"generated_utc": datetime.now(UTC).isoformat(timespec="seconds"), "meta": meta,
               "uncertain_dates": rows, "short_sessions_fmp_lacks": short_confirmed_sessions(hydrate=a.hydrate),
               "mismatch_dates": mismatch_dates(hydrate=a.hydrate)}
    except eviction.EvictedFilesError as exc:
        print(exc, file=sys.stderr)
        return 1
    a.out_json.write_text(json.dumps(rep, indent=1, default=str) + "\n", encoding="utf-8")
    a.out_md.write_text(render(rep), encoding="utf-8")
    print(f"wrote {a.out_md} and {a.out_json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
