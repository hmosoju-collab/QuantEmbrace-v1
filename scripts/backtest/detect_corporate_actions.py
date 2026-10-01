#!/usr/bin/env python3
"""Detect corporate actions in the pinned corrected lake and write an immutable ledger version.

Read-only toward the lake: the pinned artifact (dataset + snapshot + calendar) is verified
first, the whole EQ history is read, and the only thing written is a NEW ledger file under
governance/corporate_actions/ (an existing version is never overwritten).

    python scripts/backtest/detect_corporate_actions.py --version v1 \
        --dataset nse-cal-v1 --snapshot ds-55f743b2f32a4243 --calendar-version v1

No network, no credentials, no LLM, no broker.  Method and limits: qe/ai/tools/corporate_actions.py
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


if __name__ == "__main__":
    sys.exit(main())
