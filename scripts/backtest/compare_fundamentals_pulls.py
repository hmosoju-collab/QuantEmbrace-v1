#!/usr/bin/env python3
"""Re-pull comparison for FMP statements, and the as-reported check (stories E15-S2, E11-S1).

Reads only. Never fetches, never writes into the lake or the quarantine area; output goes to
stdout and, with ``--json``, to a file you name.

    # two promoted builds of one dataset (e.g. the first pull and the 2027-01-20 re-pull)
    python scripts/backtest/compare_fundamentals_pulls.py builds \\
        backtest-data/lake/fundamentals/dataset=income_statement/build=<A> \\
        backtest-data/lake/fundamentals/dataset=income_statement/build=<B> --json /tmp/cmp.json

    # two landed ingests of one dataset, straight from quarantine (mapped in memory, by FMP symbol)
    python scripts/backtest/compare_fundamentals_pulls.py ingests --dataset income_statement \\
        backtest-data/quarantine/fmp/dataset=income_statement/ingest_date=2026-12-22 \\
        backtest-data/quarantine/fmp/dataset=income_statement/ingest_date=2027-01-20

    # standard statements against FMP's as-reported filings (US, annual)
    python scripts/backtest/compare_fundamentals_pulls.py as-reported \\
        --statement-ingest income_statement=<dir> --statement-ingest balance_sheet_statement=<dir> \\
        --statement-ingest cash_flow_statement=<dir> --as-reported-ingest <dir>

Categories: UNCHANGED, VALUES_CHANGED (a number FMP had changed), FIELDS_ONLY (the set of fields
changed, no shared number did), METADATA_ONLY (filing date or currency), ONLY_A / ONLY_B.
``ingests`` compares by FMP symbol, so it needs no instrument master. ``--hydrate`` downloads
iCloud-evicted files first; without it the command stops with a list.
"""

from __future__ import annotations

import argparse
from collections.abc import Iterator
from datetime import UTC, datetime
import json
from pathlib import Path
import sys
from typing import Any

_REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_REPO / "services"))
sys.path.insert(1, str(_REPO))

from backtesting import eviction, pit  # noqa: E402
from backtesting.fundamentals_loader import (  # noqa: E402
    ObsKey,
    compare_builds,
    compare_observations,
)
from backtesting.providers import fmp  # noqa: E402
from backtesting.providers.fmp import curators_fundamentals as cf  # noqa: E402
from backtesting.providers.validate import IngestView  # noqa: E402


class SymbolIdentity:
    """Stands in for the instrument resolver when comparing raw ingests: every FMP symbol is itself."""

    build_id = "fmp-symbol"

    def resolve(self, symbol: str, on: Any = None, *, key: str = "fmp") -> str:
        return f"fmp:{symbol}"


def _view(dataset: str, ingest_dir: Path) -> IngestView:
    adapter = fmp.FmpAdapter()
    view = IngestView(adapter.spec(dataset), ingest_dir, ingest_ref=adapter.ingest_ref(ingest_dir))
    if view.structural_errors():
        raise SystemExit(f"{ingest_dir}: " + "; ".join(f.message for f in view.structural_errors()))
    return view


def ingest_rows(dataset: str, ingest_dir: Path) -> tuple[dict[str, list[dict[str, Any]]], cf.CurateReport]:
    src = cf.source_of(dataset)
    sessions = cf.default_sessions(src.market)
    return cf.map_dataset(dataset, _view(dataset, ingest_dir).responses(), SymbolIdentity(), sessions=sessions)


def ingest_observations(dataset: str, ingest_dir: Path) -> Iterator[tuple[ObsKey, dict[str, Any]]]:
    src = cf.source_of(dataset)
    files, _ = ingest_rows(dataset, ingest_dir)
    for rel, rows in files.items():
        freq = rel.split("/freq=", 1)[1].split("/", 1)[0]
        for row in rows:
            yield (src.market, src.statement, freq, row["symbol"], row["fiscal_year"], row["fiscal_period"],
                   row["period_end"]), row


def _emit(result: dict[str, Any], json_path: str | None) -> None:
    print(json.dumps({k: v for k, v in result.items() if k not in ("examples", "difference_examples")},
                     indent=2, default=str))
    if json_path:
        Path(json_path).write_text(json.dumps(result, indent=2, default=str) + "\n", encoding="utf-8")
        print(f"written: {json_path}")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--hydrate", action="store_true", help="download iCloud-evicted files first")
    sub = ap.add_subparsers(dest="command", required=True)
    b = sub.add_parser("builds", help="compare two builds")
    b.add_argument("build_a", type=Path)
    b.add_argument("build_b", type=Path)
    b.add_argument("--json")
    i = sub.add_parser("ingests", help="compare two landed ingests of one dataset")
    i.add_argument("--dataset", required=True, choices=cf.ALL_DATASETS)
    i.add_argument("ingest_a", type=Path)
    i.add_argument("ingest_b", type=Path)
    i.add_argument("--json")
    r = sub.add_parser("as-reported", help="standard statements against FMP's as-reported filings")
    r.add_argument("--statement-ingest", action="append", default=[], metavar="DATASET=DIR",
                   help="a US statement ingest (repeat for each statement)")
    r.add_argument("--as-reported-ingest", type=Path, required=True)
    r.add_argument("--json")
    args = ap.parse_args(argv)
    eviction.allow_downloads(args.hydrate)

    started = datetime.now(UTC).isoformat(timespec="seconds")
    if args.command == "builds":
        result = compare_builds(args.build_a, args.build_b).as_dict()
    elif args.command == "ingests":
        result = compare_observations(ingest_observations(args.dataset, args.ingest_a),
                                      ingest_observations(args.dataset, args.ingest_b),
                                      label_a=str(args.ingest_a), label_b=str(args.ingest_b)).as_dict()
    else:
        standard: list[dict[str, Any]] = []
        for item in args.statement_ingest:
            dataset, _, folder = item.partition("=")
            if dataset not in cf.US_DATASETS:
                raise SystemExit(f"{dataset!r} is not a US statement dataset ({sorted(cf.US_DATASETS)})")
            files, _ = ingest_rows(dataset, Path(folder))
            standard += [row for rows in files.values() for row in rows if row["fiscal_period"] == "FY"]
        view = _view(cf.AS_REPORTED, args.as_reported_ingest)
        result = cf.compare_as_reported(standard, view.responses()).as_dict()
    result["run_utc"] = started
    result["hash_version"] = pit.HASH_VERSION
    _emit(result, args.json)
    return 0


if __name__ == "__main__":
    sys.exit(main())
