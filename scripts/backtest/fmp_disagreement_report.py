#!/usr/bin/env python3
"""E14-S2: the standing provider-disagreement report.

    python3 scripts/backtest/fmp_disagreement_report.py [--out FILE.md]

Combines the reports that compare FMP with our primary sources into one page:

    NSE daily closes       docs/fmp/evidence/E10-S2-nse-eod-crosscheck.json
                           (scripts/backtest/fmp_nse_crosscheck.py)
    NSE corporate actions  docs/fmp/evidence/E12-S3-reconciliation.json
                           (story E12-S3; contract: generated_utc, gate{rule,threshold,verdict},
                           summary{…}, disagreements[{symbol, ex_date, kind, ledger, fmp, note}])
    US daily prices        docs/fmp/evidence/E10-S1-us-price-gate.json
                           (scripts/backtest/fmp_price_gate.py; symbols below the agreement rule)

A source whose JSON is absent is shown as "not yet available"; nothing is invented. Rerun
after any of the three is regenerated. The policy the page restates is docs/fmp/07 §5: a
disagreement between a primary source and FMP is recorded here; it never changes the
primary. Each line is a question for a person.

Standard library only. Reads three JSON files, writes one markdown file. No network, no key.
"""

from __future__ import annotations

import argparse
from collections import Counter
from datetime import UTC, datetime
import json
from pathlib import Path
from typing import Any

_REPO = Path(__file__).resolve().parents[2]
EVIDENCE = _REPO / "docs" / "fmp" / "evidence"
SOURCES = {
    "nse_prices": EVIDENCE / "E10-S2-nse-eod-crosscheck.json",
    "nse_corporate_actions": EVIDENCE / "E12-S3-reconciliation.json",
    "us_prices": EVIDENCE / "E10-S1-us-price-gate.json",
}
MAX_ROWS = 50


def load(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return {"_unreadable": str(exc)}


def _cell(v: Any) -> str:
    if v is None:
        return ""
    if isinstance(v, (dict, list)):
        v = json.dumps(v, sort_keys=True, default=str)
    return str(v).replace("|", "\\|").replace("\n", " ")


def _absent(name: str, key: str, story: str, rep: dict[str, Any] | None) -> tuple[dict[str, Any], list[str]]:
    status = "not yet available" if rep is None else f"unreadable: {rep['_unreadable']}"
    what = "has not been written" if rep is None else "could not be read"
    return {"source": name, "status": status}, [
        f"## {name}", "", f"{status.capitalize()}: `{SOURCES[key].relative_to(_REPO)}` ({story}) {what}.", ""]


def nse_prices(rep: dict[str, Any] | None) -> tuple[dict[str, Any], list[str]]:
    name = "NSE daily close: FMP eod-bulk vs Bhavcopy lake"
    if rep is None or "_unreadable" in rep:
        return _absent(name, "nse_prices", "story E10-S2", rep)
    items = rep.get("disagreements", [])
    kinds = Counter(x.get("kind", "?") for x in items)
    roots = rep.get("roots", {})
    corr = roots.get("corrected", {})
    row = {"source": name, "status": rep.get("verdict"), "generated": rep.get("generated_utc"),
           "rule": (rep.get("rule") or {}).get("text"), "compared": corr.get("matched"),
           "disagreements": len(items), "by_kind": dict(kinds)}
    L = [f"## {name}", "",
         f"From `{SOURCES['nse_prices'].relative_to(_REPO)}`, generated {rep.get('generated_utc')}. Verdict "
         f"**{rep.get('verdict')}** under: {row['rule']}. Evidence covers "
         f"{len((rep.get('inputs') or {}).get('dates', []))} date(s): "
         f"{', '.join((rep.get('inputs') or {}).get('dates', []))}.", "",
         f"Matched symbol-dates (corrected root) {corr.get('matched')}; within 0.1% {corr.get('agree_within_0_1pct')}; "
         f"legacy root {roots.get('legacy', {}).get('verdict')} ({roots.get('legacy', {}).get('agree_within_0_1pct')}). "
         f"Disagreements {len(items)} by kind {dict(kinds)}.", ""]
    sessions = rep.get("sessions", [])
    off = [s for s in sessions if s.get("agreement") != "agree"]
    L += [f"Session dates: {len(sessions)} requested; not agreeing with calendar v1: "
          + (", ".join(f"{s['date']} ({s['agreement']}; {s['calendar_v1']}; FMP rows {s['fmp_ns_rows']})" for s in off)
             or "none") + ".", ""]
    if items:
        L += ["| Symbol | Date | Kind | FMP | Ours | Diff |", "|---|---|---|---:|---:|---:|"]
        L += [f"| {_cell(x.get('symbol'))} | {_cell(x.get('date'))} | {_cell(x.get('kind'))} | {_cell(x.get('fmp'))} | "
              f"{_cell(x.get('ours'))} | {_cell(x.get('rel_diff'))} |" for x in items[:MAX_ROWS]]
        L += ["", f"({len(items)} in all, largest first; the source JSON has every one.)", ""]
    return row, L


def nse_actions(rep: dict[str, Any] | None) -> tuple[dict[str, Any], list[str]]:
    name = "NSE corporate actions: FMP splits/dividends vs ledger nse-ca-v1"
    if rep is None or "_unreadable" in rep:
        return _absent(name, "nse_corporate_actions", "story E12-S3", rep)
    gate = rep.get("gate") or {}
    items = rep.get("disagreements", [])
    kinds = Counter(x.get("kind", "?") for x in items)
    row = {"source": name, "status": gate.get("verdict"), "generated": rep.get("generated_utc"),
           "rule": gate.get("rule"), "compared": (rep.get("summary") or {}).get("compared"),
           "disagreements": len(items), "by_kind": dict(kinds)}
    # the rarer kinds first: a long FMP-only tail must not hide a ratio or date mismatch
    items = sorted(items, key=lambda x: (kinds[x.get("kind", "?")], str(x.get("symbol")), str(x.get("ex_date"))))
    L = [f"## {name}", "",
         f"From `{SOURCES['nse_corporate_actions'].relative_to(_REPO)}`, generated {rep.get('generated_utc')}. Gate "
         f"**{gate.get('verdict')}** under: {gate.get('rule')} (threshold {gate.get('threshold')}).", "",
         f"Summary: {_cell(rep.get('summary'))}.", "",
         f"Disagreements {len(items)} by kind {dict(kinds)}.", ""]
    if items:
        L += ["| Symbol | Ex-date | Kind | Ledger | FMP | Note |", "|---|---|---|---|---|---|"]
        L += [f"| {_cell(x.get('symbol'))} | {_cell(x.get('ex_date'))} | {_cell(x.get('kind'))} | {_cell(x.get('ledger'))} "
              f"| {_cell(x.get('fmp'))} | {_cell(x.get('note'))} |" for x in items[:MAX_ROWS]]
        L += ["", f"({len(items)} in all, rarest kinds first; the source JSON has every one.)", ""]
    return row, L


def us_prices(rep: dict[str, Any] | None) -> tuple[dict[str, Any], list[str]]:
    name = "US daily prices: FMP eod_full vs Yahoo-sourced lake"
    if rep is None or "_unreadable" in rep:
        return _absent(name, "us_prices", "story E10-S1", rep)
    g1 = rep.get("G1_agreement", {})
    below = [r for r in g1.get("per_symbol", []) if r.get("judged") and not r.get("pass")]
    row = {"source": name, "status": f"gate {rep.get('verdict')}", "generated": rep.get("generated_utc"),
           "rule": "G1: >= 99% of daily returns within 10 bps (or >= 99.9% within 10 bps + rounding bound)",
           "compared": g1.get("pooled_returns"), "disagreements": len(below),
           "by_kind": {"below_strict_rule": len(below), "below_both_rules": len(g1.get("symbols_fail", []))}}
    L = [f"## {name}", "",
         f"From `{SOURCES['us_prices'].relative_to(_REPO)}`, generated {rep.get('generated_utc')}. Gate verdict "
         f"**{rep.get('verdict')}** ({rep.get('gates')}). Symbols below the strict return rule: {len(below)}; below "
         f"both rules: {g1.get('symbols_fail')}.", ""]
    if below:
        L += ["| Symbol | Common returns | Within 10 bps | Within 10 bps + rounding | Worst returns |",
              "|---|---:|---:|---:|---|"]
        L += [f"| {r['symbol']} | {r['common_returns']} | {r['within_10bps']} | {r['within_10bps_plus_rounding']} | "
              f"{_cell('; '.join(r.get('worst', [])))} |" for r in sorted(below, key=lambda r: r["within_10bps"])[:MAX_ROWS]]
        L.append("")
    return row, L


def render(reports: dict[str, dict[str, Any] | None], *, now: str) -> str:
    rows, body = [], []
    for fn, key in ((nse_prices, "nse_prices"), (nse_actions, "nse_corporate_actions"), (us_prices, "us_prices")):
        row, lines = fn(reports.get(key))
        rows.append(row)
        body += lines
    L = ["# E14-S2 — Standing provider-disagreement report", "",
         f"Generated {now} by `scripts/backtest/fmp_disagreement_report.py`. Rerun it after any source report is "
         "regenerated; it reads their JSON and writes only this page.", "",
         "Policy (docs/fmp/07 §5): a disagreement between a primary source and FMP is recorded here. It never "
         "changes the primary. Resolving one is a person's decision, made as a new ledger, calendar or build "
         "version, never as an edit.", "",
         "| Comparison | Status | Report generated | Compared | Disagreements | By kind |",
         "|---|---|---|---:|---:|---|"]
    L += [f"| {r['source']} | {_cell(r.get('status'))} | {_cell(r.get('generated'))} | {_cell(r.get('compared'))} | "
          f"{_cell(r.get('disagreements'))} | {_cell(r.get('by_kind'))} |" for r in rows]
    L += ["", *body]
    return "\n".join(L) + "\n"


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--out", type=Path, default=EVIDENCE / "E14-S2-provider-disagreement.md")
    a = p.parse_args(argv)
    reports = {k: load(v) for k, v in SOURCES.items()}
    a.out.write_text(render(reports, now=datetime.now(UTC).isoformat(timespec="seconds")), encoding="utf-8")
    print(f"wrote {a.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
