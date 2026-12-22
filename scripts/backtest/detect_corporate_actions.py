#!/usr/bin/env python3
"""Detect corporate actions in the pinned corrected lake and write an immutable ledger version.

Read-only toward the lake: the pinned artifact (dataset + snapshot + calendar) is verified
first, the whole EQ history is read, and the only thing written is a NEW ledger file under
governance/corporate_actions/ (an existing version is never overwritten).

    # v1 (detector ca_detect/1, the default — unchanged)
    python scripts/backtest/detect_corporate_actions.py --version v1 \
        --dataset nse-cal-v1 --snapshot ds-55f743b2f32a4243 --calendar-version v1

    # v2 (detector ca_detect/2: opening gap + market adjustment, FMP as corroboration only)
    python scripts/backtest/detect_corporate_actions.py --version v2 --detector 2 \
        --fmp backtest-data/lake/reference/corporate_actions/dataset=splits_in/build=f78a0d15bb6d2eae \
        --instruments-build eb4f63ce5c8022df --compare-to v1
        [--no-fmp --out PATH]   NSE prices and volume only (a sensitivity run; written to PATH)

No network, no credentials, no LLM, no broker.  Method and limits: qe/ai/tools/corporate_actions.py
(v1) and qe/ai/tools/corporate_actions_v2.py (v2).  Writing v2 switches no consumer to it.
"""

from __future__ import annotations

import argparse
from collections import Counter
from datetime import date
from pathlib import Path
import sys

_REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_REPO))

from qe.ai.config import DataSourceConfig  # noqa: E402
from qe.ai.tools.corporate_actions import (  # noqa: E402
    DETECTOR_VERSION,
    CorporateActionLedger,
    detect,
    save_ledger,
)
from qe.ai.tools.datasource import load_calendar_or_refuse, verify_pinned_source  # noqa: E402
from qe.data.panel import load_panel, resolve_panel_files  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--version", required=True)
    ap.add_argument("--dataset", default="nse-cal-v1")
    ap.add_argument("--snapshot", default="ds-55f743b2f32a4243")
    ap.add_argument("--calendar-version", default="v1")
    ap.add_argument("--lake-root", default=None, help="default: backtest-data/lake_v2/<dataset>")
    ap.add_argument(
        "--detector",
        choices=("1", "2"),
        default="1",
        help="1 = ca_detect/1 (default), 2 = ca_detect/2",
    )
    ap.add_argument(
        "--fmp",
        type=Path,
        help="v2: a curated splits_in build or preview directory (corroboration only)",
    )
    ap.add_argument(
        "--instruments-build", help="v2: instrument-master build that resolves NSE symbols"
    )
    ap.add_argument("--data-root", type=Path, default=_REPO / "backtest-data")
    ap.add_argument(
        "--compare-to", default="v1", help="v2: the ledger version to diff against (read-only)"
    )
    ap.add_argument(
        "--no-fmp", action="store_true", help="v2: ignore FMP (sensitivity run; needs --out)"
    )
    ap.add_argument(
        "--out", type=Path, help="v2: write here instead of governance/corporate_actions/"
    )
    args = ap.parse_args(argv)

    lake_rel = args.lake_root or f"backtest-data/lake_v2/{args.dataset}"
    src = DataSourceConfig(
        dataset=args.dataset,
        lake_root=lake_rel,
        snapshot_id=args.snapshot,
        calendar_version=args.calendar_version,
    )
    cal = load_calendar_or_refuse(args.calendar_version, _REPO)
    lake = verify_pinned_source(src, _REPO, cal)  # full re-hash; raises DataSourceRefused
    print(f"verified {args.dataset} / {args.snapshot} (calendar {cal.version})")

    start, end = cal.coverage
    files = resolve_panel_files(lake, start, end)
    panel = load_panel(files, start, end)
    volume = (panel.turnover / panel.close).where(panel.close > 0)
    if args.detector == "2":
        return _main_v2(args, files, panel, volume, cal, start, end)
    actions = detect(panel.close, volume)
    led = CorporateActionLedger(
        args.version,
        args.snapshot,
        actions,
        {
            "detector": DETECTOR_VERSION,
            "dataset": args.dataset,
            "calendar_version": cal.version,
            "calendar_digest": cal.digest,
            "panel": f"{panel.close.shape[0]} sessions x {panel.close.shape[1]} symbols",
            "authoritative_actions_feed_consulted": False,
            "note": "detected from raw closes; flags windows, never adjusts prices",
        },
    )
    path = save_ledger(led, _REPO)
    print(f"ledger {led.version} digest {led.digest[:16]}…  actions: {len(actions)}")
    print("  by confidence:", dict(Counter(a.confidence for a in actions)))
    print("  by year      :", dict(sorted(Counter(a.ex_date.year for a in actions).items())))
    for a in actions:
        if a.ex_date >= date(2025, 9, 1):
            print(f"  {a.ex_date} {a.symbol:14s} x{a.price_ratio:<8g} snap {a.snapped_ratio:<7g} {a.confidence} vol x{a.volume_ratio}")
    print(f"written: {path}")
    return 0


# ── v2 ───────────────────────────────────────────────────────────────────────
V2_HEADER = {
    "title": "NSE corporate-action ledger v2 (detector ca_detect/2)",
    "status": (
        "A new version beside v1. v1 is unchanged and remains what every consumer reads; "
        "switching a consumer to v2 is a separate operator decision."
    ),
    "what_changed": [
        "Price evidence: besides v1's raw close ratio, the opening gap (open_t / close_{t-1}) divided by "
        "the day's cross-sectional median gap, and the close ratio divided by the day's median close ratio. "
        "Any of the three within 2.5% (v1's tolerance) of a target snaps.",
        "Plausibility checks: the move is more than two Rs 0.05 ticks, the close is within 20% of the adjusted "
        "base (NSE price bands) and the session opened on the new price basis. Failures are listed under "
        "'demoted' with the reason.",
        "FMP Indian splits (RESEARCH_ONLY build) corroborate: a same-day FMP row with a matching factor raises "
        "confidence to HIGH; FMP's exact terms may be the ratio when the NSE price matches them within 2.5%. "
        "FMP rows that NSE prices do not show are never entries; they are listed under "
        "'fmp_only_not_confirmed_by_nse_prices' with the reason.",
        "FMP terms within the price band: when no NSE measure snaps but FMP lists a same-day row and an NSE "
        "measure of a candidate break is within 20% (NSE price band) of FMP's factor, the event is entered at "
        "FMP's factor as MEDIUM (price_evidence WITHIN_BAND_OF_FMP); NSE prices alone would not enter it.",
        "Same-day split + bonus: split into one entry per FMP row when FMP's rows multiply to the NSE ratio, "
        "or into the FMP row plus a MEDIUM 'RESIDUAL' entry when the remainder is a clean ratio.",
    ],
    "why": [
        "E12-S3 (docs/fmp/evidence/E12-S3-reconciliation.md): v1 missed real splits when the stock also moved "
        "on the ex-date (TATASTEEL 2022-07-28 close ratio 0.1046, IRCTC 2021-10-28 0.2212, CANBK 2024-05-15 "
        "0.2100), and flagged breaks that are probably not share-count actions (ZEEL 2024-01-23).",
        "On NSE the base price is adjusted before the open, so the open carries the share-count change and "
        "the rest of the session carries the stock's own move (TATASTEEL opened at 98.10 after 959.40: 0.1023).",
    ],
    "unchanged": [
        "NSE prices are primary (ADR-045); FMP is corroboration only.",
        "Candidate thresholds (0.75 / 1.35), snap tolerance (2.5%), market guard (median |move| < 5%), "
        "volume rule and clean-ratio list are v1's.",
        "The ledger flags windows; it never adjusts prices.",
    ],
    "evidence_note": "docs/fmp/evidence/E12-S3-ledger-v2.md",
}


def _load_open(files: list[Path], close_index, start: date, end: date):
    import pandas as pd
    import pyarrow.dataset as ds

    df = (
        ds.dataset([str(f) for f in files], format="parquet")
        .to_table(columns=["timestamp", "symbol", "open"])
        .to_pandas()
    )
    df["date"] = pd.to_datetime(df["timestamp"]).dt.tz_convert("Asia/Kolkata").dt.normalize()
    df = df[
        (df["date"] >= pd.Timestamp(start, tz="Asia/Kolkata"))
        & (df["date"] <= pd.Timestamp(end, tz="Asia/Kolkata"))
    ]
    return df.pivot_table(index="date", columns="symbol", values="open").reindex(close_index)


def _fmp_by_symbol(fmp_dir: Path, symbols, data_root: Path, build_id: str | None):
    """FMP share-count rows keyed by the NSE symbol the instrument master resolves on each ex-date."""
    sys.path.insert(0, str(_REPO / "services"))
    sys.path.insert(0, str(_REPO / "scripts" / "backtest"))
    import reconcile_corporate_actions as rc

    from qe.ai.tools.corporate_actions_v2 import FmpRow

    rows, meta = rc.read_fmp(fmp_dir)
    events = [e for e in rc.fmp_events(rows) if e.action_type in rc.SHARE_COUNT]
    instruments, used_build = rc.load_instruments(data_root, build_id)
    by_iid: dict[str, list] = {}
    for e in events:
        by_iid.setdefault(e.instrument_id, []).append(e)
    out: dict[str, list] = {}
    for sym in symbols:
        for cand in instruments.resolver.candidates(str(sym), key="nse"):
            for e in by_iid.get(cand.instrument_id, []):
                if (
                    instruments.resolver.resolve(str(sym), on=e.ex_date, key="nse")
                    != cand.instrument_id
                ):
                    continue
                terms = (
                    f"{e.ratio_numerator:g}:{e.ratio_denominator:g}"
                    if e.ratio_numerator is not None and e.ratio_denominator is not None
                    else ""
                )
                out.setdefault(str(sym), []).append(
                    FmpRow(e.ex_date, e.price_factor, e.action_type, terms)
                )
    return out, meta, used_build, len(events)


def _diff(prev_entries: list[dict], actions) -> dict:
    v2 = {}
    for a in actions:
        v2.setdefault((a.symbol, a.ex_date.isoformat()), []).append(a)
    prev = {(e["symbol"], e["ex_date"]): e for e in prev_entries}
    added = sorted(k for k in v2 if k not in prev)
    removed = sorted(k for k in prev if k not in v2)
    confidence, ratio, split = [], [], []
    for k, e in sorted(prev.items()):
        if k not in v2:
            continue
        acts = v2[k]
        if len(acts) > 1:
            split.append(
                {
                    "symbol": k[0],
                    "ex_date": k[1],
                    "previous": f"{e['snapped_ratio']:g} {e['confidence']}",
                    "now": " + ".join(
                        f"{a.snapped_ratio:g} {a.confidence} ({a.component})" for a in acts
                    ),
                }
            )
            continue
        a = acts[0]
        if a.confidence != e["confidence"]:
            confidence.append(
                {
                    "symbol": k[0],
                    "ex_date": k[1],
                    "previous": e["confidence"],
                    "now": a.confidence,
                    "why": "FMP corroborates"
                    if a.fmp_corroborated and not a.volume_corroborated
                    else "volume rule against the v2 ratio",
                }
            )
        if abs(a.snapped_ratio / e["snapped_ratio"] - 1) > 1e-6:
            ratio.append(
                {
                    "symbol": k[0],
                    "ex_date": k[1],
                    "previous": e["snapped_ratio"],
                    "now": a.snapped_ratio,
                    "measure": a.snap_measure,
                    "source": a.snap_source,
                }
            )
    return {
        "added": [f"{s} {d}" for s, d in added],
        "removed": [f"{s} {d}" for s, d in removed],
        "confidence_changed": confidence,
        "ratio_changed": ratio,
        "split_into_components": split,
    }


def _shown(p: Path) -> str:
    p = Path(p).resolve()
    return str(p.relative_to(_REPO)) if p.is_relative_to(_REPO) else str(p)


def _main_v2(args, files, panel, volume, cal, start, end) -> int:
    import json

    from qe.ai.tools.corporate_actions_v2 import (
        DETECTOR_VERSION_V2,
        PRICE_BAND,
        build_ledger_doc,
        detect_v2,
        ledger_path_v2,
        save_ledger_doc,
    )

    if args.no_fmp and not args.out:
        raise SystemExit(
            "--no-fmp writes a sensitivity ledger, not a governance version: give --out"
        )
    open_ = _load_open(files, panel.close.index, start, end)
    fmp, fmp_meta, build_used, n_fmp = {}, {}, None, 0
    if not args.no_fmp:
        if not args.fmp:
            raise SystemExit("--detector 2 needs --fmp (or --no-fmp)")
        fmp, fmp_meta, build_used, n_fmp = _fmp_by_symbol(
            args.fmp, panel.close.columns, args.data_root, args.instruments_build
        )
    result = detect_v2(open_, panel.close, volume, fmp)

    prev_path = _REPO / "governance" / "corporate_actions" / f"nse-ca-{args.compare_to}.json"
    prev_doc = json.loads(prev_path.read_text(encoding="utf-8"))
    changes = _diff(prev_doc["entries"], result.actions)
    demoted_prev = {(d.symbol, d.ex_date.isoformat()) for d in result.demoted}
    unexplained = [k for k in changes["removed"] if tuple(k.split(" ")) not in demoted_prev]
    if unexplained:  # every previous event is either carried or demoted with a reason
        raise SystemExit(f"previous events neither carried nor demoted: {unexplained}")
    changes["previous_version"] = {
        "version": prev_doc["version"],
        "digest": prev_doc["digest"],
        "entries": len(prev_doc["entries"]),
    }
    changes["demoted_from_previous"] = [
        d.to_json()
        for d in result.demoted
        if f"{d.symbol} {d.ex_date.isoformat()}" in changes["removed"]
    ]

    acts = result.actions
    summary = {
        "entries": len(acts),
        "by_confidence": dict(sorted(Counter(a.confidence for a in acts).items())),
        "by_snap_measure": dict(sorted(Counter(a.snap_measure for a in acts).items())),
        "by_snap_source": dict(sorted(Counter(a.snap_source for a in acts).items())),
        "by_price_evidence": dict(sorted(Counter(a.price_evidence for a in acts).items())),
        "fmp_corroborated": sum(a.fmp_corroborated for a in acts),
        "volume_corroborated": sum(a.volume_corroborated for a in acts),
        "components": dict(sorted(Counter(a.component for a in acts if a.component).items())),
        "symbol_dates": len({(a.symbol, a.ex_date) for a in acts}),
        "demoted": len(result.demoted),
        "fmp_only": len(result.fmp_only),
        "fmp_only_detectable": sum(x.detectable for x in result.fmp_only),
        "fmp_only_by_reason": dict(
            sorted(
                Counter(
                    x.reason.split(":")[0].split(";")[0]
                    if not x.reason.startswith("factor")
                    else "factor below the detection threshold"
                    for x in result.fmp_only
                ).items()
            )
        ),
        "added_vs_previous": len(changes["added"]),
        "removed_vs_previous": len(changes["removed"]),
    }
    provenance = {
        "detector": DETECTOR_VERSION_V2,
        "dataset": args.dataset,
        "calendar_version": cal.version,
        "calendar_digest": cal.digest,
        "panel": f"{panel.close.shape[0]} sessions x {panel.close.shape[1]} symbols",
        "price_band": PRICE_BAND,
        "fmp_consulted": not args.no_fmp,
        "fmp_build": None if args.no_fmp else _shown(args.fmp),
        "fmp_trust": None
        if args.no_fmp
        else "RESEARCH_ONLY / SINGLE_SOURCE: corroboration only (ADR-045)",
        "fmp_curator_version": fmp_meta.get("curator_version"),
        "fmp_share_count_rows": n_fmp,
        "instruments_build": build_used,
        "authoritative_actions_feed_consulted": False,
        "note": "detected from raw NSE opens and closes; flags windows, never adjusts prices",
    }
    doc = build_ledger_doc(
        args.version,
        args.snapshot,
        result,
        header=V2_HEADER,
        provenance=provenance,
        summary=summary,
        changes_vs_previous=changes,
    )
    path = save_ledger_doc(doc, args.out or ledger_path_v2(args.version, _REPO))
    print(
        f"ledger {args.version} ({DETECTOR_VERSION_V2}) digest {doc['digest'][:16]}…  entries: {len(acts)}"
    )
    print("  summary:", json.dumps(summary))
    print(
        f"  vs {args.compare_to}: +{len(changes['added'])} added, -{len(changes['removed'])} demoted, "
        f"{len(changes['confidence_changed'])} confidence changes, {len(changes['ratio_changed'])} ratio changes, "
        f"{len(changes['split_into_components'])} split into components"
    )
    print(f"written: {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
