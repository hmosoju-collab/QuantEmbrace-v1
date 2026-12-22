#!/usr/bin/env python3
"""Instrument master — build lake/reference/instruments from our own evidence (story E08-S1),
optionally enriched from FMP profiles (story E12-S1).

    python scripts/backtest/build_instrument_master.py report [--out FILE.md]
    python scripts/backtest/build_instrument_master.py build  [--snapshot]
    python scripts/backtest/build_instrument_master.py snapshot [--build ID]

    # with FMP enrichment
    python scripts/backtest/build_instrument_master.py report --preview-fmp-ingest YYYY-MM-DD [--out FILE.md]
    python scripts/backtest/build_instrument_master.py report --enrich-with-fmp-profiles [BUILD_ID]
    python scripts/backtest/build_instrument_master.py build  --enrich-with-fmp-profiles [BUILD_ID] [--snapshot]

    # US extension (story E12-S2): a new build = a base build + US rows from FMP reference tables
    python scripts/backtest/build_instrument_master.py extend-us --base BUILD_ID [--profiles-build ID]
        [--delisted-build ID] [--symbol-changes-build ID] [--membership-build ID] [--current-build ID]
        [--write] [--out FILE.md]
    # preview on a SCRATCH data root only (refused for backtest-data):
    python scripts/backtest/build_instrument_master.py stage-preview --data-root DIR --ingest-date YYYY-MM-DD \
        --instruments-build ID
    python scripts/backtest/build_instrument_master.py extend-us --data-root DIR --base ID ... --allow-unapproved-preview

What each command does:
    report    read the inputs, work out the table and print the coverage report. Writes nothing
              in the data folder (with --out, one markdown file where you say). Runs on any
              Python 3.11+; needs no pandas or pyarrow.
    build     the same, then write the table to a NEW directory
              backtest-data/lake/reference/instruments/build=<id>/. The same inputs give the
              same id, so running it again writes nothing. Needs pyarrow.
    snapshot  pin a build with the lake's snapshot mechanism (qe.data.snapshot). Needs qe.

FMP enrichment (adds a missing ISIN, sector, industry, the BSE cross-listing and the US
exchange, under the matching rules in services/backtesting/instrument_enrichment.py; no
value from the NSE equity master is ever replaced):
    --enrich-with-fmp-profiles [BUILD_ID]
              read a PROMOTED build of backtest-data/lake/reference/fmp_profiles (the only
              build when no id is given). Works with report and build. Needs pyarrow.
    --preview-fmp-ingest YYYY-MM-DD
              report only. Read the UNAPPROVED quarantine ingest
              backtest-data/quarantine/fmp/dataset=profile_bulk/ingest_date=<date>/ and show
              what enrichment would do, so the approval can be decided with the result in
              view. Writes nothing in the data folder. build refuses this flag.

Inputs, all read-only:
    * directory NAMES under <lake root>/ohlcv/market=/segment=/symbol=/interval=/year=
      (default roots: lake and lake_v2/nse-cal-v1). No Parquet file is opened, so this works
      while lake files are evicted from local disk.
    * backtest-data/reference/symbol_map/equity_l.csv   (NSE equity master: ISIN, name, listing date)
    * backtest-data/reference/us_universe.json          (asset type for the US symbols it lists)

No network, no key. Provider data is read only when one of the two FMP flags is given.
No existing lake file is modified or removed. If iCloud has evicted a file a command needs,
the command stops and lists it; --hydrate downloads exactly those files first.

US extension (services/backtesting/instrument_us.py):
    extend-us      reads one base build (schema 1) and one build each of lake/reference/fmp_profiles,
                   fmp_delisted, fmp_symbol_changes, fmp_sp500_current and index_membership/
                   dataset=sp500_constituent_history (each the only build unless named) and reports
                   the US rows it would add. With --write it writes them as a NEW build (schema 2);
                   the base build is untouched. Only approved (promoted) evidence builds are read,
                   unless --allow-unapproved-preview, which is refused for the repository's data folder.
    stage-preview  curates the quarantine ingests of that date into PREVIEW builds under a scratch
                   --data-root (never backtest-data), so extend-us and the universe loader can be
                   tried on real data before anything is approved. Membership is mapped with
                   --instruments-build.

Exit codes: 0 done · 1 refused (inconsistent inputs, missing file, bad arguments).
"""

from __future__ import annotations

import argparse
from datetime import date
from pathlib import Path
import sys

_REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_REPO / "services"))
sys.path.insert(1, str(_REPO))  # snapshot imports qe.data.snapshot

from backtesting import eviction  # noqa: E402
from backtesting import instrument_master as im  # noqa: E402
from backtesting.providers.base import ProviderError  # noqa: E402

DATA_ROOT = _REPO / "backtest-data"


def _summary(report: dict, build_id: str, *, preview: bool = False) -> None:
    print(f"Preview id     {build_id}  (no build exists under it)" if preview else f"Build id       {build_id}")
    print(f"Directories    {report['symbol_dirs_total']} symbol= directories scanned, "
          f"{report['symbol_dirs_with_row']} with a row")
    print(f"Rows           {report['rows_total']}: {report['rows_with_isin']} with an ISIN, "
          f"{report['rows_without_isin']} without")
    for name, slot in report["per_lake_root"].items():
        print(f"  {name:58s} {slot['symbol_dirs']:5d} dirs  {slot['with_isin']:5d} ISIN  {slot['without_isin']:5d} no ISIN")
    gap = report["nse_eq_without_isin"]
    print(f"NSE no ISIN    {gap['count']} ({gap['still_in_latest_year']} still present in the latest year)")
    print(f"Legacy names   {len(report['legacy_dir_names_confirmed'])} mapped back, "
          f"{len(report['legacy_dir_names_unresolved'])} left unconfirmed")
    print(f"Year gaps      {report['rows_with_year_gap']} rows")
    print(f"US asset type  {report['us_rows_with_asset_type']} known, {report['us_rows_without_asset_type']} unknown")
    if report["oddities"]:
        print(f"Ignored        {len(report['oddities'])} unexpected entries (listed in the report)")
    if report.get("enrichment"):
        _enrichment_summary(report["enrichment"])


def _enrichment_summary(section: dict) -> None:
    from backtesting import instrument_enrichment as enr

    print(f"FMP profiles   {enr.describe_source(section['source']).replace('`', '')}")
    for scope, slot in section["isin_coverage"].items():
        print(f"  {scope:8s} rows with ISIN  {slot['with_isin_before']:5d} before  {slot['with_isin_after']:5d} after  "
              f"of {slot['rows']}   ({slot['received_isin']} received one, "
              f"{section['rows_with_classification'][scope]} have a sector or industry)")
    identified = section["nse_rows_with_isin"]
    print(f"  NSE rows that had an ISIN: {identified['matched_by_isin']} matched by ISIN, "
          f"{len(identified['matched_by_symbol'])} by symbol, {identified['no_fmp_profile']} no FMP profile")
    print(f"  BSE cross-listings {section['bse_cross_listings']}   conflicts {len(section['conflicts'])}   "
          f"symbol differs {len(section['symbol_differs'])}   ISIN collisions {len(section['isin_collisions'])}")
    for scope, reasons in section["not_filled"].items():
        detail = ", ".join(f"{k} {v}" for k, v in reasons.items()) or "none"
        print(f"  {scope:8s} not filled: {detail}")
    print(f"  US symbols with no usable FMP match: {len(section['us_without_usable_fmp_match'])}")
    print(f"  Values from the NSE master replaced by FMP: {section['master_values_replaced']}")


_PREVIEW_NOTICE = ("PREVIEW — the FMP profiles are read from UNAPPROVED quarantine data. This shows what "
                   "enrichment would do; it approves nothing and builds nothing.")


def _enrichment_source(args: argparse.Namespace):
    """The enrichment source the flags name, or None. Raises ProviderError on a bad combination."""
    promoted, preview = args.enrich_with_fmp_profiles, args.preview_fmp_ingest
    if promoted is None and preview is None:
        return None  # own evidence only: the provider layer is not even imported
    from backtesting import instrument_enrichment as enr

    if promoted is not None and preview is not None:
        raise ProviderError("give --enrich-with-fmp-profiles or --preview-fmp-ingest, not both")
    if preview is not None:
        if args.command != "report":
            raise ProviderError("--preview-fmp-ingest reads unapproved quarantine data and works with report "
                                "only; build accepts a promoted profiles build (--enrich-with-fmp-profiles)")
        try:
            return enr.PreviewProfiles(date.fromisoformat(preview))
        except ValueError:
            raise ProviderError(f"--preview-fmp-ingest {preview!r} is not a date (YYYY-MM-DD)") from None
    return enr.PromotedProfiles(promoted or None)


def _extend_us(args: argparse.Namespace, data_root: Path) -> int:
    from backtesting import instrument_us as us

    sources = us.ReferenceSources(profiles=args.profiles_build, delisted=args.delisted_build,
                                  symbol_changes=args.symbol_changes_build, membership=args.membership_build,
                                  current=args.current_build, allow_unapproved=args.allow_unapproved_preview)
    planned = us.plan(data_root, args.base, sources)
    section = planned.report["us_extension"]
    if planned.preview:
        print("PREVIEW — built from unapproved evidence; not for research.\n")
    print(f"{'Preview id' if planned.preview else 'Build id':14s} {planned.build_id}  (base {args.base})")
    print(f"Universe       {section['universe']['tickers']} tickers; rows added {section['rows_added']} "
          f"({section['rows_added_isin_basis']} ISIN, {section['rows_added_symbol_basis']} symbol; "
          f"{section['rows_added_no_dates']} without dates)")
    print(f"Reuse          {section['tickers_by_reuse']}; rename-bounded starts {section['start_bounded_by_rename']}; "
          f"ISIN collisions {len(section['isin_collisions'])}")
    if args.out:
        out = Path(args.out)
        if out.resolve().is_relative_to(data_root.resolve()):
            print("REFUSED: --out must be outside the data folder")
            return 1
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(us.render_markdown(planned.report, build_id=planned.build_id), encoding="utf-8")
        print(f"Report         {out}")
    if not args.write:
        print("\nREPORT ONLY — nothing was written in the data folder (add --write to build).")
        return 0
    result = us.build(data_root, args.base, sources)
    state = "already existed — nothing was written" if result["already_existed"] else "written"
    print(f"Build          {result['build_id']}  ({state})")
    print(f"Directory      {result['build_dir']}")
    return 0


def _stage_preview(args: argparse.Namespace) -> int:
    from backtesting import instrument_us as us
    from backtesting.instrument_resolver import InstrumentResolver
    from backtesting.providers.fmp import curators_reference as cr

    if not args.data_root:
        print("REFUSED: stage-preview needs --data-root (a scratch folder, never backtest-data)")
        return 1
    data_root = Path(args.data_root)
    try:
        day = date.fromisoformat(args.ingest_date)
    except ValueError:
        print(f"REFUSED: --ingest-date {args.ingest_date!r} is not a date (YYYY-MM-DD)")
        return 1
    us.refuse_real_root(data_root, "staging a preview build")  # before anything is read
    resolver = InstrumentResolver.from_lake(data_root, args.instruments_build)
    for dataset, curator in cr.curators(resolver).items():
        ref = f"quarantine/fmp/dataset={dataset}/ingest_date={day.isoformat()}"
        meta = us.stage_preview_build(data_root, curator, data_root / ref, ingest_ref=ref)
        state = "already existed" if meta.get("already_existed") else "staged"
        print(f"{dataset:28s} build {meta['build_id']}  {meta['rows']:6d} rows  ({state}, PREVIEW)")
    return 0


def main(argv: list[str] | None = None) -> int:
    try:
        return _main(argv)
    finally:
        eviction.allow_downloads(False)  # --hydrate applies to this command only


def _main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    sub = ap.add_subparsers(dest="command", required=True)
    for name, text in (("report", "print the coverage report; write nothing in the data folder"),
                       ("build", "write the table to a new build directory"),
                       ("snapshot", "pin a build"),
                       ("extend-us", "US extension: report, or --write a new build on top of a base build"),
                       ("stage-preview", "stage PREVIEW evidence builds from quarantine under a scratch data root")):
        p = sub.add_parser(name, help=text)
        p.add_argument("--data-root", help="scratch data root (required)" if name == "stage-preview"
                       else argparse.SUPPRESS)  # tests and previews only
        p.add_argument("--hydrate", action="store_true",
                       help="download iCloud-evicted files this command needs, instead of stopping with the list")
        if name == "extend-us":
            p.add_argument("--base", required=True, help="base instrument-master build id (schema 1)")
            for flag in ("profiles", "delisted", "symbol-changes", "membership", "current"):
                p.add_argument(f"--{flag}-build", help=f"build id of the {flag} evidence table (default: the only one)")
            p.add_argument("--allow-unapproved-preview", action="store_true",
                           help="also accept PREVIEW evidence builds (refused for backtest-data)")
            p.add_argument("--write", action="store_true", help="write the new build")
            p.add_argument("--out", help="also write the report as markdown to this file")
            continue
        if name == "stage-preview":
            p.add_argument("--ingest-date", required=True, help="the quarantine ingest date, YYYY-MM-DD")
            p.add_argument("--instruments-build", required=True, help="instruments build the membership is mapped with")
            continue
        if name != "snapshot":
            p.add_argument("--roots", help="comma-separated lake roots under the data folder "
                                           f"(default {','.join(im.DEFAULT_ROOTS)})")
            p.add_argument("--out", help="also write the coverage report as markdown to this file")
            p.add_argument("--enrich-with-fmp-profiles", nargs="?", const="", default=None, metavar="BUILD_ID",
                           help="enrich from a PROMOTED build of lake/reference/fmp_profiles "
                                "(the only build when no id is given)")
            p.add_argument("--preview-fmp-ingest", metavar="YYYY-MM-DD",
                           help="report only: preview enrichment from the UNAPPROVED quarantine ingest of "
                                "profile_bulk for that date. Writes nothing in the data folder"
                           if name == "report" else argparse.SUPPRESS)
        if name == "build":
            p.add_argument("--snapshot", action="store_true", help="snapshot the build when it is written")
        if name == "snapshot":
            p.add_argument("--build", help="build id; needed only when several builds exist")
    args = ap.parse_args(argv)
    eviction.allow_downloads(args.hydrate)
    data_root = Path(args.data_root) if args.data_root else DATA_ROOT
    try:
        if args.command == "extend-us":
            return _extend_us(args, data_root)
        if args.command == "stage-preview":
            return _stage_preview(args)
        if args.command == "snapshot":
            manifest = im.snapshot(data_root, args.build)
            print(f"Snapshot       {manifest['snapshot_id']}  ({manifest['n_files']} files)")
            return 0
        roots = tuple(r.strip() for r in args.roots.split(",") if r.strip()) if args.roots else im.DEFAULT_ROOTS
        enrichment = _enrichment_source(args)
        planned = im.plan(data_root, roots, enrichment=enrichment)
        if planned.preview:
            print(_PREVIEW_NOTICE + "\n")
        _summary(planned.report, planned.build_id, preview=planned.preview)
        if args.out:
            out = Path(args.out)
            if out.resolve().is_relative_to(data_root.resolve()):
                print("REFUSED: --out must be outside the data folder")
                return 1
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(im.render_markdown(planned.report, build_id=planned.build_id), encoding="utf-8")
            print(f"Report         {out}")
        if args.command == "report":
            print("\nREPORT ONLY — nothing was written in the data folder.")
            if planned.preview:
                print(_PREVIEW_NOTICE)
            return 0
        result = im.build(data_root, roots, enrichment=enrichment)
        state = "already existed — nothing was written" if result["already_existed"] else "written"
        print(f"Build          {result['build_id']}  ({state})")
        print(f"Directory      {result['build_dir']}")
        if args.snapshot:
            manifest = im.snapshot(data_root, result["build_id"])
            print(f"Snapshot       {manifest['snapshot_id']}  ({manifest['n_files']} files)")
        return 0
    except ProviderError as exc:
        print(f"REFUSED: {exc}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
