#!/usr/bin/env python3
"""Story E05-S1 — read the trial responses and compute the follow-up results (offline).

    python3 docs/fmp/evidence/E05-S1-analysis.py            # prints JSON
    python3 docs/fmp/evidence/E05-S1-analysis.py --write    # also writes E05-S1-results.json beside this file

Reads only: backtest-data/quarantine/fmp-trials/E05-S1/ (the trial responses),
backtest-data/reference/symbol_map/equity_l.csv (NSE equity master) and the usage ledger.
No network, no key. Standard library only.
"""

from __future__ import annotations

import collections
import csv
import gzip
import json
from pathlib import Path
import sys

REPO = Path(__file__).resolve().parents[3]
TRIAL = REPO / "backtest-data" / "quarantine" / "fmp-trials" / "E05-S1"
INDIAN_EXCHANGES = {"NSE", "BSE"}


def responses(dataset: str) -> list[tuple[dict, list[dict]]]:
    """(request params, rows) for every accepted response of a trial dataset."""
    out = []
    for ingest in sorted(TRIAL.glob(f"dataset={dataset}/ingest_date=*")):
        seen = {}
        for line in (ingest / "_manifest.jsonl").read_text().splitlines():
            record = json.loads(line)
            if record.get("body_file"):
                seen[record["request_hash"]] = record
        for record in seen.values():
            body = json.loads(gzip.decompress((ingest / record["body_file"]).read_bytes()) or b"[]")
            out.append((record["params"], body if isinstance(body, list) else [body]))
    return out


def indian(symbol: str | None, exchange: str | None = None) -> bool:
    return bool(symbol) and (symbol.endswith((".NS", ".BO")) or exchange in INDIAN_EXCHANGES)


def span(values: list[str]) -> dict:
    values = sorted(v for v in values if v)
    return {"oldest": values[0], "newest": values[-1]} if values else {"oldest": None, "newest": None}


def main() -> int:
    with open(REPO / "backtest-data/reference/symbol_map/equity_l.csv", encoding="utf-8-sig", newline="") as fh:
        reader = csv.reader(fh)
        header = [c.strip() for c in next(reader)]
        nse_isins = {row[header.index("ISIN NUMBER")].strip() for row in reader if row}
    results: dict = {}

    # 1. delisted companies, paged to the end
    pages = responses("delisted_companies")
    rows = [r for _, page in pages for r in page]
    by_exchange = collections.Counter(r.get("exchange") for r in rows)
    india = [r for r in rows if indian(r.get("symbol"), r.get("exchange"))]
    keys = collections.Counter((r.get("symbol"), r.get("delistedDate")) for r in rows)
    results["delisted_companies"] = {
        "pages_with_rows": sum(1 for _, page in pages if page),
        "requests": len(pages),
        "rows": len(rows),
        "duplicate_symbol_date_rows": sum(n - 1 for n in keys.values() if n > 1),
        "delisted_date": span([r.get("delistedDate") for r in rows]),
        "rows_by_decade": dict(sorted(collections.Counter((r.get("delistedDate") or "????")[:3] + "0s" for r in rows).items())),
        "top_exchanges": by_exchange.most_common(12),
        "indian_rows": len(india),
        "indian_by_exchange": dict(collections.Counter(r.get("exchange") for r in india)),
        "indian_delisted_date": span([r.get("delistedDate") for r in india]),
        "indian_sample": [f"{r['symbol']} {r.get('delistedDate')}" for r in india[:8]],
    }

    # 2. symbol changes, one call with a large limit
    changes = [r for _, page in responses("t_symbol_change_limit") for r in page]
    india_changes = [r for r in changes if indian(r.get("oldSymbol")) or indian(r.get("newSymbol"))]
    real_dates = [r.get("date") for r in changes if (r.get("date") or "") > "1971"]
    results["symbol_changes"] = {
        "rows": len(changes),
        "date": span([r.get("date") for r in changes]),
        "date_ignoring_epoch_placeholders": span(real_dates),
        "rows_dated_1970_or_earlier": len(changes) - len(real_dates),
        "rows_by_year_last_6": dict(sorted(collections.Counter((r.get("date") or "")[:4] for r in changes).items())[-6:]),
        "indian_rows": len(india_changes),
        "indian_date": span([r.get("date") for r in india_changes]),
        "indian_sample": [f"{r.get('date')} {r.get('oldSymbol')} -> {r.get('newSymbol')}" for r in india_changes[:8]],
        "suffix_counts": collections.Counter(
            (r.get("newSymbol") or "").rpartition(".")[2] if "." in (r.get("newSymbol") or "") else "(none)"
            for r in changes).most_common(8),
    }

    # 3. price history before the 5,000-row cap, and BSE history for a dual-listed name
    depth: dict = {}
    for params, page in responses("eod_full"):
        slot = depth.setdefault(params["symbol"], {"requests": 0, "rows": 0, "dates": []})
        slot["requests"] += 1
        slot["rows"] += len(page)
        slot["dates"] += [r["date"] for r in page]
    for slot in depth.values():
        dates = slot.pop("dates")
        slot.update(span(dates))
        slot["rows_before_2006"] = sum(1 for d in dates if d < "2006-01-01")
    results["eod_depth"] = depth

    # 4. economic indicators
    econ = {}
    for dataset in ("t_economic_indicators_dated", "t_economic_indicators_window"):
        for params, page in responses(dataset):
            key = f"{params['name']} from={params.get('from')} to={params.get('to')}"
            econ[key] = {"rows": len(page), **span([r.get("date") for r in page])}
    results["economic_indicators"] = econ

    # 4b. intraday depth: one week at six points in time
    intraday: dict = {}
    for dataset in ("t_intraday_5min", "t_intraday_1hour"):
        for params, page in responses(dataset):
            intraday.setdefault(dataset.removeprefix("t_intraday_"), {}).setdefault(params["symbol"], {})[
                params["from"]] = len(page)
    results["intraday_rows_by_week_start"] = {k: {s: dict(sorted(w.items())) for s, w in v.items()}
                                              for k, v in intraday.items()}

    # 5. India VIX
    vix_hits = [r for _, page in responses("t_search_symbol") for r in page]
    results["india_vix"] = {
        "search_name_India_VIX_rows": sum(len(p) for q, p in responses("t_search_name")),
        "search_symbol_rows": {q["query"]: len(p) for q, p in responses("t_search_symbol")},
        "search_symbol_VIX_indian_hits": [r for r in vix_hits if indian(r.get("symbol"), r.get("exchange"))
                                          or "india" in json.dumps(r).lower()],
        "eod_rows_for_^INDIAVIX": depth.get("^INDIAVIX", {}).get("rows"),
    }

    # 6. BSE-only candidates
    nse_listing = {}  # isin -> symbols FMP returns for it
    for params, page in responses("search_isin"):
        nse_listing[params["isin"]] = sorted(r.get("symbol") for r in page)
    candidates = []
    for params, page in responses("profile"):
        if not page:
            candidates.append({"symbol": params["symbol"], "profile": "empty"})
            continue
        p = page[0]
        isin = p.get("isin") or None
        candidates.append({
            "symbol": p.get("symbol"), "name": p.get("companyName"), "isin": isin, "ipo_date": p.get("ipoDate"),
            "actively_trading": p.get("isActivelyTrading"), "is_etf": p.get("isEtf"), "is_fund": p.get("isFund"),
            "in_nse_equity_master": isin in nse_isins if isin else None,
            "fmp_symbols_for_isin": nse_listing.get(isin) if isin else None,
        })
    candidates.sort(key=lambda c: c["symbol"])

    def bse_only(c: dict) -> bool:
        listed = c.get("fmp_symbols_for_isin")
        return (bool(c.get("isin")) and c.get("in_nse_equity_master") is False and not c.get("is_etf")
                and not c.get("is_fund") and listed is not None and not any(s.endswith(".NS") for s in listed))

    results["bse_only_candidates"] = {
        "profiles": len(candidates),
        "with_isin": sum(1 for c in candidates if c.get("isin")),
        "isin_in_nse_equity_master": sum(1 for c in candidates if c.get("in_nse_equity_master")),
        "isin_checked_with_search_isin": sum(1 for c in candidates if c.get("fmp_symbols_for_isin") is not None),
        "bse_only": [c for c in candidates if bse_only(c)],
        "not_bse_only": [f"{c['symbol']}: " + ("no ISIN" if not c.get("isin") else "ISIN in NSE master"
                         if c.get("in_nse_equity_master") else "ETF or fund" if c.get("is_etf") or c.get("is_fund")
                         else "ISIN search not run" if c.get("fmp_symbols_for_isin") is None else "FMP has an .NS listing")
                         for c in candidates if not bse_only(c)],
    }

    # 7. what the story spent, from the usage ledger (trial job ids all carry this ingest date and these datasets)
    datasets = {p.name.removeprefix("dataset=") for p in TRIAL.glob("dataset=*")}
    calls = decoded = wire = 0
    first_trial_ts = None
    for line in (REPO / "governance/providers/fmp-usage.jsonl").read_text().splitlines():
        entry = json.loads(line)
        if entry["dataset"] in datasets and (entry["dataset"] != "profile" or entry["ts_utc"] > "2026-12-21T18"):
            calls += 1
            decoded += entry["decoded_bytes"]
            wire += entry["wire_bytes"]
            first_trial_ts = first_trial_ts or entry["ts_utc"]
    results["spend"] = {"calls": calls, "decoded_bytes": decoded, "wire_bytes": wire, "first_call_utc": first_trial_ts,
                        "budget": {"calls": 700, "decoded_bytes": 150_000_000}}

    text = json.dumps(results, indent=2, sort_keys=True, default=str)
    print(text)
    if "--write" in sys.argv:
        (Path(__file__).with_name("E05-S1-results.json")).write_text(text + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
