#!/usr/bin/env python3
"""Reconcile FMP Indian splits with the detector ledger ``nse-ca-v1`` (story E12-S3). No network.

    python scripts/backtest/reconcile_corporate_actions.py --fmp DIR
        [--ledger governance/corporate_actions/nse-ca-v1.json]
        [--universe docs/fmp/evidence/universes/in_universe.txt]
        [--instruments-build ID] [--data-root backtest-data]
        [--window-start 2019-08-26] [--window-end 2026-09-30]
        [--out-md docs/fmp/evidence/E12-S3-reconciliation.md]
        [--out-json docs/fmp/evidence/E12-S3-reconciliation.json]
        [--notes FILE]     Markdown appended as "Reviewer notes" (analysis; never changes the verdict)

``--fmp`` is a curated ``splits_in`` output: a preview directory written by
``FmpAdapter.curate`` or a promoted build directory (``_build.json`` present, read through
``reference_tables.read_table``). Its Parquet files must be corporate actions at the schema
version this code reads.

What it does: applies the gate declared below (``GATE_TEXT``, written before any result was
seen) and writes a Markdown report and a JSON file. The JSON contract, read by the standing
provider-disagreement report (E14-S2):

    {"generated_utc", "gate": {"rule", "threshold", "verdict"},
     "summary": {counts …}, "disagreements": [{"symbol", "ex_date", "kind", "ledger", "fmp", "note"}]}

What it never does: change the ledger (a new ledger version is a human decision), change the FMP
rows (they stay SINGLE_SOURCE), fetch anything, or approve anything. It reads the instrument
master and the curated files and writes only the two report files.
"""

from __future__ import annotations

import argparse
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime
import json
import math
from pathlib import Path
import sys
from typing import Any

_REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_REPO / "services"))

from backtesting.instrument_resolver import InstrumentResolver  # noqa: E402

LEDGER = _REPO / "governance" / "corporate_actions" / "nse-ca-v1.json"
UNIVERSE = _REPO / "docs" / "fmp" / "evidence" / "universes" / "in_universe.txt"
OUT_MD = _REPO / "docs" / "fmp" / "evidence" / "E12-S3-reconciliation.md"
OUT_JSON = _REPO / "docs" / "fmp" / "evidence" / "E12-S3-reconciliation.json"
DATA_ROOT = _REPO / "backtest-data"
# The ledger's panel is nse-cal-v1, 2019-08-23 to 2026-09-30 (docs/fmp/02); the first date a
# one-day ratio exists is the second session.
WINDOW = (date(2019, 8, 26), date(2026, 9, 30))

THRESHOLD = 0.90
TOLERANCE = 0.025  # the detector's own snap tolerance (qe/ai/tools/corporate_actions.py)
NEAR_DAYS = 5
SHARE_COUNT = ("SPLIT", "BONUS", "SPLIT_OR_BONUS", "CONSOLIDATION")
# What the detector can see (ca_detect/1): a one-day ratio <= 0.75 or >= 1.35 that snaps to these.
DETECT_DOWN, DETECT_UP = 0.75, 1.35
_CLEAN = (1 / 2, 1 / 3, 2 / 3, 1 / 4, 1 / 5, 1 / 6, 1 / 8, 1 / 10, 1 / 20)
CLEAN_RATIOS = tuple(sorted({*_CLEAN, *(1 / r for r in _CLEAN)}))

GATE_DECLARED_UTC = "2026-12-22T16:20:00Z"  # before any splits_in data existed on disk
GATE_RULE = ("Of the compared ledger events with confidence HIGH, at least 90% are matched: FMP has, for the "
             "same instrument and ex-date, a share-count row whose price_factor is within 2.5% of the "
             "ledger's snapped_ratio (or same-day rows whose factors multiply to it).")
GATE_TEXT = f"""\
Declared at {GATE_DECLARED_UTC}, before any `splits_in` data existed on disk and before any
comparison was run. Unchanged since.

**Scope.** Ledger `governance/corporate_actions/nse-ca-v1.json` (detector `ca_detect/1`, read-only).
Overlap window 2019-08-26 to 2026-09-30: the ledger's panel is `nse-cal-v1`, 2019-08-23 to
2026-09-30 (docs/fmp/02), and the first date a one-day ratio can be measured is the second session.
A ledger event is **compared** when its NSE symbol maps to an instrument in the instrument master
(`nse` key, as of the ex-date) and that instrument's FMP symbol was in the `splits_in` request list
(`docs/fmp/evidence/universes/in_universe.txt`). Other ledger events are counted as not compared,
with the reason.

**Match.** A compared ledger event is matched when FMP has, for the same instrument and the same
ex-date, a share-count row (SPLIT_OR_BONUS or CONSOLIDATION) whose `price_factor` is within 2.5%
of the ledger's `snapped_ratio` (2.5% is the detector's own snap tolerance). Two or more FMP rows on
that date whose factors multiply to within 2.5% of the ledger ratio also match (a split and a bonus
on one day show as one price move).

**Rule.** Of the compared ledger events with confidence HIGH, at least **90%** are matched.
Verdict PASS or FAIL; NO_DATA when nothing can be compared.

**Reported, not gated.** The match rate for MEDIUM-confidence events (the detector marks these as
uncorroborated by volume; some are known tick-size artefacts, for example UVSL in 2019). Every
disagreement in either direction is listed:

| Kind | Meaning |
|---|---|
| `RATIO_MISMATCH` | Same instrument and ex-date, factors differ by more than 2.5% |
| `DATE_MISMATCH` | No FMP row on the ex-date, but one within 5 calendar days with a matching factor |
| `LEDGER_ONLY` | A compared ledger event with no FMP counterpart |
| `FMP_ONLY` | An FMP share-count row in the window, for an instrument in our NSE lake, with no ledger event. The note says when the detector could not have seen it (factor between 0.75 and 1.35, or not one of its clean ratios) |

The result is a report. It does not change the ledger (a new ledger version is a human decision),
it does not change the FMP rows (they stay `SINGLE_SOURCE`), and it approves nothing."""


# ── inputs ───────────────────────────────────────────────────────────────────
@dataclass(frozen=True)
class LedgerEvent:
    symbol: str
    ex_date: date
    kind: str
    ratio: float  # snapped price ratio, close_t / close_{t-1}
    confidence: str

    def describe(self) -> str:
        return f"{self.kind} price ratio {self.ratio:g} ({self.confidence})"


@dataclass(frozen=True)
class FmpEvent:
    instrument_id: str
    ex_date: date
    action_type: str
    price_factor: float
    ratio_numerator: float | None
    ratio_denominator: float | None
    action_seq: int = 0

    def describe(self) -> str:
        terms = (f"{self.ratio_numerator:g}:{self.ratio_denominator:g}, "
                 if self.ratio_numerator is not None and self.ratio_denominator is not None else "")
        return f"{self.action_type} {terms}factor {self.price_factor:.6g} on {self.ex_date}"


def load_ledger(path: Path) -> tuple[dict[str, Any], list[LedgerEvent]]:
    doc = json.loads(Path(path).read_text(encoding="utf-8"))
    events = [LedgerEvent(e["symbol"], date.fromisoformat(e["ex_date"]), e["kind"], float(e["snapped_ratio"]),
                          e["confidence"]) for e in doc["entries"]]
    header = {k: doc.get(k) for k in ("version", "digest", "detector", "source_snapshot_id")}
    return header | {"entries": len(events)}, events


def fmp_events(rows: Iterable[Mapping[str, Any]]) -> list[FmpEvent]:
    return [FmpEvent(r["instrument_id"], r["ex_date"], r["action_type"], float(r["price_factor"]),
                     r.get("ratio_numerator"), r.get("ratio_denominator"), int(r.get("action_seq") or 0))
            for r in rows if r.get("price_factor") is not None]


@dataclass(frozen=True)
class Instruments:
    """What the reconciliation needs from one instrument-master build."""

    resolver: InstrumentResolver
    nse_symbol: Mapping[str, str]  # instrument_id -> NSE symbol (instruments in our NSE lake)
    fmp_symbol: Mapping[str, str]  # instrument_id -> FMP symbol

    @classmethod
    def from_rows(cls, rows: Iterable[Mapping[str, Any]], *, build_id: str) -> Instruments:
        rows = list(rows)
        nse, fmp = {}, {}
        for row in rows:
            symbols = row.get("provider_symbols") or {}
            if isinstance(symbols, str):
                symbols = json.loads(symbols) if symbols.strip() else {}
            if symbols.get("nse"):
                nse[row["instrument_id"]] = symbols["nse"]
            if symbols.get("fmp"):
                fmp[row["instrument_id"]] = symbols["fmp"]
        return cls(InstrumentResolver.from_rows(rows, build_id=build_id), nse, fmp)


# ── the comparison ───────────────────────────────────────────────────────────
def _close(a: float, b: float) -> bool:
    return abs(a / b - 1.0) <= TOLERANCE


def detectable(factor: float) -> tuple[bool, str]:
    """Could ca_detect/1 have flagged a price move of this factor? (yes/no, why not)."""
    if DETECT_DOWN < factor < DETECT_UP:
        return False, f"factor {factor:.4g} is between {DETECT_DOWN} and {DETECT_UP}: below the detector's threshold"
    if not any(_close(factor, t) for t in CLEAN_RATIOS):
        return False, f"factor {factor:.4g} is not one of the detector's clean ratios"
    return True, ""


def reconcile(ledger: list[LedgerEvent], fmp: list[FmpEvent], instruments: Instruments, *,
              requested: set[str], window: tuple[date, date] = WINDOW) -> dict[str, Any]:
    """Apply the declared gate. ``requested``: FMP symbols the splits_in ingest asked for."""
    start, end = window
    fetched = {iid for iid, sym in instruments.fmp_symbol.items() if sym in requested}
    share = [e for e in fmp if e.action_type in SHARE_COUNT]
    by_instrument: dict[str, list[FmpEvent]] = {}
    for event in share:
        by_instrument.setdefault(event.instrument_id, []).append(event)
    used: set[FmpEvent] = set()
    disagreements: list[dict[str, Any]] = []
    not_compared: Counter = Counter()
    not_compared_examples: dict[str, list[str]] = {}
    compared: Counter = Counter()  # confidence -> events
    matched: Counter = Counter()
    kinds: Counter = Counter()
    pending: list[tuple[LedgerEvent, str]] = []

    in_window = [e for e in ledger if start <= e.ex_date <= end]
    for event in sorted(in_window, key=lambda e: (e.ex_date, e.symbol)):
        iid = instruments.resolver.resolve(event.symbol, on=event.ex_date, key="nse")
        reason = None
        if iid is None:
            reason = "no instrument for the NSE symbol in the instrument master"
        elif iid not in fetched:
            reason = ("the instrument has no FMP symbol" if iid not in instruments.fmp_symbol
                      else "its FMP symbol was not in the splits_in request list")
        if reason:
            not_compared[reason] += 1
            not_compared_examples.setdefault(reason, []).append(f"{event.symbol} {event.ex_date}")
            continue
        compared[event.confidence] += 1
        same_day = [f for f in by_instrument.get(iid, []) if f.ex_date == event.ex_date]
        if any(_close(f.price_factor, event.ratio) for f in same_day):
            hit = next(f for f in same_day if _close(f.price_factor, event.ratio))
            used.add(hit)
            matched[event.confidence] += 1
            kinds["MATCH"] += 1
            continue
        if len(same_day) > 1 and _close(math.prod(f.price_factor for f in same_day), event.ratio):
            used.update(same_day)
            matched[event.confidence] += 1
            kinds["MATCH_COMBINED"] += 1
            continue
        if same_day:
            used.update(same_day)
            kinds["RATIO_MISMATCH"] += 1
            disagreements.append(_entry(event.symbol, event.ex_date, "RATIO_MISMATCH", event,
                                        "; ".join(f.describe() for f in same_day),
                                        "same ex-date, factors differ by more than 2.5%"))
            continue
        pending.append((event, iid))

    for event, iid in pending:  # second pass, after every exact match has taken its FMP row
        near = [f for f in by_instrument.get(iid, []) if f not in used
                and abs((f.ex_date - event.ex_date).days) <= NEAR_DAYS and _close(f.price_factor, event.ratio)]
        if near:
            hit = min(near, key=lambda f: abs((f.ex_date - event.ex_date).days))
            used.add(hit)
            kinds["DATE_MISMATCH"] += 1
            days = (hit.ex_date - event.ex_date).days
            disagreements.append(_entry(event.symbol, event.ex_date, "DATE_MISMATCH", event, hit.describe(),
                                        f"FMP's date is {days:+d} calendar day(s) from the ledger's"))
        else:
            kinds["LEDGER_ONLY"] += 1
            disagreements.append(_entry(event.symbol, event.ex_date, "LEDGER_ONLY", event, None,
                                        "no FMP share-count row for this instrument within 5 days"))

    fmp_in_window = [f for f in share if start <= f.ex_date <= end]
    fmp_only_detectable = 0
    for f in sorted(fmp_in_window, key=lambda f: (f.ex_date, f.instrument_id, f.action_seq)):
        if f in used or f.instrument_id not in instruments.nse_symbol:
            continue
        seen, why = detectable(f.price_factor)
        fmp_only_detectable += seen
        kinds["FMP_ONLY"] += 1
        note = why or "the detector could have seen this move; check the NSE closes on that date"
        disagreements.append(_entry(instruments.nse_symbol[f.instrument_id], f.ex_date, "FMP_ONLY", None,
                                    f.describe(), note))

    high = compared["HIGH"]
    rate = matched["HIGH"] / high if high else None
    verdict = "NO_DATA" if not high else ("PASS" if rate >= THRESHOLD else "FAIL")
    medium = compared["MEDIUM"]
    summary = {
        "window": [start.isoformat(), end.isoformat()],
        "ledger_events": len(ledger),
        "ledger_events_in_window": len(in_window),
        "compared": sum(compared.values()),
        "compared_high": high,
        "compared_medium": medium,
        "matched_high": matched["HIGH"],
        "matched_medium": matched["MEDIUM"],
        "match_rate_high": None if rate is None else round(rate, 4),
        "match_rate_medium": round(matched["MEDIUM"] / medium, 4) if medium else None,
        "not_compared": dict(sorted(not_compared.items())),
        "by_kind": dict(sorted(kinds.items())),
        "fmp_rows": len(fmp),
        "fmp_share_count_rows": len(share),
        "fmp_share_count_rows_in_window": len(fmp_in_window),
        "fmp_only": kinds["FMP_ONLY"],
        "fmp_only_detectable": fmp_only_detectable,
        "requested_fmp_symbols": len(requested),
        "instruments_requested": len(fetched),
    }
    disagreements.sort(key=lambda d: (d["ex_date"], d["symbol"], d["kind"]))
    return {"gate": {"rule": GATE_RULE, "threshold": THRESHOLD, "verdict": verdict},
            "summary": summary, "disagreements": disagreements,
            "not_compared_examples": dict(sorted(not_compared_examples.items()))}


def _entry(symbol: str, ex_date: date, kind: str, ledger: LedgerEvent | None, fmp: str | None, note: str) -> dict[str, Any]:
    return {"symbol": symbol, "ex_date": ex_date.isoformat(), "kind": kind,
            "ledger": ledger.describe() if ledger else None, "fmp": fmp, "note": note}


# ── reading the curated FMP output ───────────────────────────────────────────
def read_fmp(path: Path) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Rows of every Parquet file under a curated preview or build directory, and where they came from."""
    from backtesting import reference_tables as rt

    path = Path(path)
    files = sorted(p for p in path.rglob("*.parquet"))
    if not files:
        raise SystemExit(f"no Parquet file under {path}")
    rows: list[dict[str, Any]] = []
    meta: dict[str, Any] = {"files": [str(p.relative_to(path)) for p in files]}
    for file in files:
        rel = str(file.relative_to(path))
        if (path / "_build.json").is_file():
            table = rt.read_table(rt.CORPORATE_ACTIONS, path, file=rel)
        else:
            import pyarrow.parquet as pq

            table = pq.read_table(file, partitioning=None)
            version = (table.schema.metadata or {}).get(b"schema_version", b"").decode()
            if version != str(rt.CORPORATE_ACTIONS.schema_version):
                raise SystemExit(f"{file}: schema_version {version!r}, this script reads "
                                 f"{rt.CORPORATE_ACTIONS.schema_version}")
        md = {k.decode(): v.decode() for k, v in (table.schema.metadata or {}).items()}
        meta.update({k: md[k] for k in ("provider_dataset", "curator_version", "table") if k in md})
        rows.extend(table.to_pylist())
    refs = sorted({r["raw_ref"].partition("#")[0] for r in rows})
    meta["ingest"] = refs
    return rows, meta


def read_requested(path: Path) -> set[str]:
    return {line.strip() for line in Path(path).read_text(encoding="utf-8").splitlines() if line.strip()}


def load_instruments(data_root: Path, build_id: str | None) -> tuple[Instruments, str]:
    from backtesting import instrument_master as im

    builds = im.list_builds(Path(data_root))
    if build_id is not None:
        builds = [b for b in builds if b["build_id"] == build_id]
    if not builds:
        raise SystemExit(f"no instrument-master build {build_id or ''} under {data_root}")
    chosen = builds[-1]
    rows = im.read_instruments(Path(chosen["build_dir"])).to_pylist()
    return Instruments.from_rows(rows, build_id=chosen["build_id"]), chosen["build_id"]


# ── the report ───────────────────────────────────────────────────────────────
def render_markdown(result: Mapping[str, Any], context: Mapping[str, Any]) -> str:
    s, gate = result["summary"], result["gate"]
    pct = lambda v: "n/a" if v is None else f"{v:.1%}"  # noqa: E731
    lines = [
        "# E12-S3 — FMP Indian splits against the detector ledger `nse-ca-v1`", "",
        f"Generated {result['generated_utc']} by `scripts/backtest/reconcile_corporate_actions.py` (no network).", "",
        f"**Verdict: {gate['verdict']}** — HIGH-confidence match rate {pct(s['match_rate_high'])} "
        f"({s['matched_high']} of {s['compared_high']}), threshold {gate['threshold']:.0%}.", "",
        "This is a report. It changes neither the ledger nor the FMP rows and approves nothing.", "",
        "## Inputs", "",
        f"- Ledger: `{context['ledger_path']}` version `{context['ledger']['version']}`, digest "
        f"`{context['ledger']['digest']}`, {context['ledger']['entries']} events.",
        f"- FMP: `{context['fmp_path']}` ({', '.join(context['fmp'].get('files', []))}); ingest "
        f"{', '.join(f'`{r}`' for r in context['fmp'].get('ingest', []))}; curator version "
        f"`{context['fmp'].get('curator_version', '?')}`.",
        f"- Instrument master build `{context['instrument_build']}`.",
        f"- Request list: `{context['universe_path']}` ({s['requested_fmp_symbols']} symbols; "
        f"{s['instruments_requested']} map to instruments).", "",
        "## Pre-declared gate", "", GATE_TEXT, "",
        "## Results", "",
        "| Measure | Value |", "|---|---|",
        f"| Window | {s['window'][0]} to {s['window'][1]} |",
        f"| Ledger events / in window | {s['ledger_events']} / {s['ledger_events_in_window']} |",
        f"| Compared (HIGH / MEDIUM) | {s['compared']} ({s['compared_high']} / {s['compared_medium']}) |",
        f"| Matched HIGH | {s['matched_high']} of {s['compared_high']} ({pct(s['match_rate_high'])}) |",
        f"| Matched MEDIUM (not gated) | {s['matched_medium']} of {s['compared_medium']} ({pct(s['match_rate_medium'])}) |",
        f"| FMP rows / share-count rows / share-count rows in window | {s['fmp_rows']} / {s['fmp_share_count_rows']} / "
        f"{s['fmp_share_count_rows_in_window']} |",
        f"| FMP-only rows (of which the detector could have seen) | {s['fmp_only']} ({s['fmp_only_detectable']}) |",
    ]
    for kind, count in s["by_kind"].items():
        lines.append(f"| {kind} | {count} |")
    lines += ["", "### Ledger events not compared", ""]
    if not s["not_compared"]:
        lines.append("None.")
    for reason, count in s["not_compared"].items():
        examples = result.get("not_compared_examples", {}).get(reason, [])
        lines.append(f"- {reason}: {count} — {', '.join(examples)}")
    lines += ["", f"## Disagreements ({len(result['disagreements'])})", ""]
    if result["disagreements"]:
        lines += ["| Symbol | Ex-date | Kind | Ledger | FMP | Note |", "|---|---|---|---|---|---|"]
        for d in result["disagreements"]:
            lines.append(f"| {d['symbol']} | {d['ex_date']} | {d['kind']} | {d['ledger'] or '—'} | {d['fmp'] or '—'} | "
                         f"{d['note']} |")
    else:
        lines.append("None.")
    notes = (context.get("notes") or "").strip()
    if notes:
        lines += ["", "## Reviewer notes", "",
                  "Written after the results were seen. They explain disagreements; they do not change the "
                  "gate or the verdict.", "", notes]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--fmp", type=Path, required=True)
    parser.add_argument("--ledger", type=Path, default=LEDGER)
    parser.add_argument("--universe", type=Path, default=UNIVERSE)
    parser.add_argument("--data-root", type=Path, default=DATA_ROOT)
    parser.add_argument("--instruments-build")
    parser.add_argument("--window-start", type=date.fromisoformat, default=WINDOW[0])
    parser.add_argument("--window-end", type=date.fromisoformat, default=WINDOW[1])
    parser.add_argument("--out-md", type=Path, default=OUT_MD)
    parser.add_argument("--out-json", type=Path, default=OUT_JSON)
    parser.add_argument("--notes", type=Path)
    args = parser.parse_args(argv)

    ledger_header, ledger = load_ledger(args.ledger)
    rows, fmp_meta = read_fmp(args.fmp)
    instruments, build_id = load_instruments(args.data_root, args.instruments_build)
    requested = read_requested(args.universe)
    result = reconcile(ledger, fmp_events(rows), instruments, requested=requested,
                       window=(args.window_start, args.window_end))
    result = {"generated_utc": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"), **result}

    def shown(p: Path) -> str:
        p = Path(p).resolve()
        return str(p.relative_to(_REPO)) if p.is_relative_to(_REPO) else str(p)

    context = {"ledger_path": shown(args.ledger), "ledger": ledger_header, "fmp_path": shown(args.fmp),
               "fmp": fmp_meta, "instrument_build": build_id, "universe_path": shown(args.universe),
               "notes": args.notes.read_text(encoding="utf-8") if args.notes else ""}
    payload = {"generated_utc": result["generated_utc"], "gate": result["gate"], "summary": result["summary"],
               "disagreements": result["disagreements"],
               "inputs": {"ledger": ledger_header, "ledger_path": context["ledger_path"], "fmp": fmp_meta,
                          "instrument_build": build_id, "universe": context["universe_path"],
                          "gate_declared_utc": GATE_DECLARED_UTC},
               "not_compared_examples": result["not_compared_examples"]}
    args.out_json.write_text(json.dumps(payload, indent=1) + "\n", encoding="utf-8")
    args.out_md.write_text(render_markdown(result, context), encoding="utf-8")
    s = result["summary"]
    print(f"verdict {result['gate']['verdict']}: HIGH matched {s['matched_high']}/{s['compared_high']}, "
          f"MEDIUM {s['matched_medium']}/{s['compared_medium']}, {len(result['disagreements'])} disagreement(s)")
    print(f"wrote {shown(args.out_md)} and {shown(args.out_json)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

