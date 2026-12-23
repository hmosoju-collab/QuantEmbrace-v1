#!/usr/bin/env python3
"""FMP ingest — operator command: plan, fetch into quarantine, validate, promote, snapshot,
report usage, and plan refreshes (stories E09-S4, E09-S5, E17-S1 and E14-S1).

    python scripts/backtest/fmp_ingest.py datasets
    python scripts/backtest/fmp_ingest.py plan     --dataset profile --symbols AAPL,MSFT
    python scripts/backtest/fmp_ingest.py fetch    --dataset profile --symbols AAPL,MSFT --yes
    python scripts/backtest/fmp_ingest.py validate --dataset profile
    python scripts/backtest/fmp_ingest.py registry
    python scripts/backtest/fmp_ingest.py promote  --dataset profile
    python scripts/backtest/fmp_ingest.py snapshot --dataset profile
    python scripts/backtest/fmp_ingest.py usage    [--days N] [--json]
    python scripts/backtest/fmp_ingest.py refresh-plan [--as-of DATE] [--dataset X] [--symbols-out DIR] [--json]

    --symbols A,B / --symbols-file FILE     values for the "symbol" scope key
    --set key=v1,v2  (repeatable)           values for any other scope key (period, exchange, from, to …)
                                            several keys make a cross product
    --max-calls N / --max-mb M              override the job's hard caps (default 1.5 x the estimate)
    --ingest-date YYYY-MM-DD                resume a job started on an earlier day
    --trial NAME [--catalog FILE]           a verification pull (parameter discovery, depth checks):
                                            lands under backtest-data/quarantine/fmp-trials/NAME/, apart
                                            from real ingests; metered in the same usage ledger; can never
                                            be promoted. --catalog names a catalog of the hypotheses being
                                            tried and is accepted only together with --trial.

What each command does:
    datasets  list the catalog. No network, no key.
    plan      expand the dataset over the scope; print estimated calls and bytes, the job's hard
              caps, trailing-30-day usage and the ceiling. No network, no key.
    fetch     print the same plan, then — only with --yes — run it. Refuses to start if the
              estimate would take trailing usage past the ceiling, or if another job holds the lock.
    validate  check a landed ingest (default: the latest one) and write _gate_report.json and
              _gate_report.md next to it. No network, no key. Changes no raw file.
    registry  show what a human has approved in governance/providers/fmp-datasets.toml.
    promote   build the curated table from a validated ingest into a NEW build directory in the
              lake. Refuses, writing nothing, unless the registry approves that ingest's gate
              report (by path and SHA-256), the report is a PASS, and the ingest is unchanged.
              This command never edits the registry: approval is a person editing that file.
    snapshot  pin a promoted build with the lake's snapshot mechanism.
    usage     report what our usage ledger holds for the last N days (default 30): totals, share of
              the ceiling and of the published allowance, by dataset, by day, the largest jobs, and
              non-200 and truncated responses. --json prints the same as JSON and nothing else.
              No network, no key. Reads the ledger only; writes nothing.
    refresh-plan  read the landing area (which ingests exist, their dates, their manifests and the
              landed calendars) and print, per dataset, whether a refresh is due under the policy in
              services/backtesting/providers/refresh.py, with the exact fetch commands (shown without
              --yes). No network, no key, never fetches. Writes nothing, except symbol files in the
              directory given with --symbols-out (which must be outside backtest-data/).

Guarantees (docs/fmp/09, ADR-046/048):
    * plan writes nothing. fetch and validate write ONLY under backtest-data/quarantine/fmp/ (LOW trust;
      quarantine/fmp-trials/NAME/ with --trial), and fetch appends to governance/providers/fmp-usage.jsonl
    * promote writes ONLY a new build=<id> directory; no existing lake file is modified or removed
    * resumable: rerun the same command — a response already on disk is never requested again
    * per-job caps are hard stops; a 429 stops the job, and so does a refused key or plan (401/402/403);
      nothing raises its own limits
    * fetch (on a resume), validate, promote and snapshot stop with a list if iCloud has evicted a file they need;
      --hydrate downloads exactly those files first
    * the key is read from FMP_PROVIDER_API_KEY (environment or .env) only when a fetch starts;
      it is never printed, logged or written

Exit codes: 0 done (fetch complete · validate PASS · promoted · snapshotted · usage reported ·
              refresh plan printed, whatever it says is due)
            2 fetch stopped or incomplete (rerun to resume) · validate FAIL
            1 refused / bad input.

Backtest/research only. No broker. No paper/live state. No AWS. Standard library only, except
that promote needs pyarrow and snapshot needs qe: run those two with the research interpreter.
"""

from __future__ import annotations

import argparse
from collections.abc import Callable
from datetime import date
import json
from pathlib import Path
import sys
from typing import Any

_REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_REPO / "services"))
sys.path.insert(1, str(_REPO))  # snapshot imports qe.data.snapshot

from backtesting import eviction  # noqa: E402
from backtesting.providers import fmp, refresh  # noqa: E402
from backtesting.providers.base import PlanEstimate, ProviderError  # noqa: E402
from backtesting.providers.ingest import count_checkpoints  # noqa: E402
from backtesting.providers.usage import GB, MB, format_bytes  # noqa: E402

WITHIN = 1.5  # acceptance band: actual bytes within this factor of the plan


def _scope_sets(args: argparse.Namespace) -> dict[str, list[str]]:
    sets: dict[str, list[str]] = {}

    def add(key: str, values: list[str]) -> None:
        cleaned = [v.strip() for v in values if v.strip()]
        if not cleaned:
            raise SystemExit(f"no values given for scope key {key!r}")
        sets.setdefault(key, []).extend(cleaned)

    if args.symbols:
        add("symbol", args.symbols.split(","))
    if args.symbols_file:
        lines = Path(args.symbols_file).read_text(encoding="utf-8").splitlines()
        add("symbol", [ln for ln in lines if ln.strip() and not ln.lstrip().startswith("#")])
    for item in args.set or []:
        if "=" not in item:
            raise SystemExit(f"--set expects key=v1,v2 (got {item!r})")
        key, _, values = item.partition("=")
        add(key.strip(), values.split(","))
    return sets


def _print_plan(adapter: fmp.FmpAdapter, plan: PlanEstimate, ingest_dir: Path) -> bool:
    """Print the plan and the usage position. Returns False if the pre-flight would refuse."""
    spec = adapter.spec(plan.dataset)
    trailing = adapter.ledger.trailing()
    projected = trailing.decoded_bytes + plan.est_decoded_bytes
    done = count_checkpoints(ingest_dir)
    print(f"Dataset        {plan.dataset}  ->  {spec.path}   (paging: {spec.paging}, row cap: {spec.row_cap})")
    print(f"Scope items    {len(plan.scopes)}   e.g. {dict(plan.scopes[0])}")
    print(f"Estimate       {plan.est_calls} calls, {format_bytes(plan.est_decoded_bytes)} decoded   [ESTIMATE]")
    for note in plan.notes:
        print(f"               {note}")
    print(f"Hard caps      {plan.max_calls} calls, {format_bytes(plan.max_decoded_bytes)} decoded (the job stops at either)")
    print(f"Usage          trailing {trailing.window_days} days: {format_bytes(trailing.decoded_bytes)} decoded in "
          f"{trailing.calls} calls (from our ledger)")
    print(f"After this job {format_bytes(projected)} projected, ceiling {format_bytes(adapter.ceiling_bytes)}")
    print(f"Lands in       {ingest_dir}")
    print(f"Already there  {done} response(s) on disk (a rerun does not request these again)")
    if projected > adapter.ceiling_bytes:
        print("REFUSED        the estimate would take usage past the ceiling. Nothing will be sent.")
        return False
    return True


def cmd_datasets(adapter: fmp.FmpAdapter) -> int:
    print(f"{'dataset':38s} {'paging':12s} {'cap':>6s}  {'scope':18s} {'markets':10s} path")
    for name, spec in sorted(adapter.catalog().items()):
        print(f"{name:38s} {spec.paging:12s} {spec.row_cap or '-':>6}  {','.join(spec.scope) or '-':18s} "
              f"{','.join(spec.markets):10s} {spec.path}")
    return 0


def cmd_plan_or_fetch(adapter: fmp.FmpAdapter, args: argparse.Namespace, *, do_fetch: bool) -> int:
    scope: dict[str, Any] = {"sets": _scope_sets(args)}
    if args.max_calls is not None:
        scope["max_calls"] = args.max_calls
    if args.max_mb is not None:
        scope["max_decoded_bytes"] = int(args.max_mb * MB)
    plan = adapter.plan(args.dataset, scope)
    ingest_date = date.fromisoformat(args.ingest_date) if args.ingest_date else fmp.today_utc()
    ingest_dir = adapter.ingest_dir(args.dataset, ingest_date)

    allowed = _print_plan(adapter, plan, ingest_dir)
    if not do_fetch:
        print("\nPLAN ONLY — no request was made and no key was read.")
        return 0 if allowed else 1
    if not allowed:
        return 1
    if not args.yes:
        print("\nNot started: add --yes to run this plan. No request was made and no key was read.")
        return 1

    print("\nFetching …")
    result = adapter.fetch(plan, ingest_dir)
    fetched = result["decoded_bytes_fetched"]
    print(f"\nRequests       {result['requests_fetched']} sent, {result['requests_replayed']} replayed from disk")
    print(f"Bytes          {format_bytes(fetched)} decoded, {format_bytes(result['wire_bytes_fetched'])} on the wire")
    print(f"Scope items    {result['scopes_complete']} complete ({result['scopes_empty']} of them empty), "
          f"{len(result['scopes_incomplete'])} incomplete, {result['scopes_not_run']} not run")
    if result["requests_replayed"] == 0 and plan.est_decoded_bytes:
        ratio = fetched / plan.est_decoded_bytes
        verdict = "within" if 1 / WITHIN <= ratio <= WITHIN else "OUTSIDE"
        print(f"Plan accuracy  actual / estimate = {ratio:.2f}  ({verdict} the {WITHIN}x band)")
    for item in result["scopes_incomplete"][:20]:
        print(f"  INCOMPLETE   {item['scope']}  ->  {item['reason']}")
    if result["stop_reason"]:
        print(f"STOPPED        {result['stop_reason']}")
    print(f"Manifest       {Path(result['ingest_dir']) / '_manifest.jsonl'}")
    if not result["ok"]:
        stop = result["stop_reason"] or ""
        if "HTTP 429" in stop:
            print("Not complete. FMP is rate-limiting this key: do NOT rerun now. Wait, then resume by hand.")
        elif "was refused" in stop:
            print("Not complete. Fix the key or the plan first; a rerun now would be refused again.")
        else:
            resume = "" if args.ingest_date else f" --ingest-date {ingest_date.isoformat()}"
            print(f"Not complete. To resume, rerun the same command{resume and ' with' + resume}.")
    return 0 if result["ok"] else 2


def _ingest_dir(adapter: fmp.FmpAdapter, args: argparse.Namespace) -> Path:
    if args.ingest_date:
        return adapter.ingest_dir(args.dataset, date.fromisoformat(args.ingest_date))
    return adapter.latest_ingest_dir(args.dataset)


def cmd_validate(adapter: fmp.FmpAdapter, args: argparse.Namespace) -> int:
    ingest_dir = _ingest_dir(adapter, args)
    report = adapter.validate(args.dataset, ingest_dir)
    counts = report["counts"]
    print(f"Dataset        {report['dataset']}")
    print(f"Ingest         {report['ingest']}")
    print(f"Responses      {counts['responses']} on disk, {format_bytes(counts['decoded_bytes'])} decoded, "
          f"{counts['rows']} rows")
    print(f"Scope items    {counts['scope_items_complete']} complete ({counts['scope_items_empty']} of them empty), "
          f"{counts['scope_items_incomplete']} incomplete")
    for finding in report["findings"]:
        count = f" x{finding['count']}" if finding["count"] else ""
        print(f"  {finding['severity']:5s}  {finding['check']}: {finding['message']}{count}")
        for example in finding["examples"][:5]:
            print(f"           {example}")
    print(f"Verdict        {report['verdict']}  ({report['errors']} error(s), {report['warnings']} warning(s))")
    print(f"Report         {report['report_path']}")
    print(f"Report SHA-256 {report['report_sha256']}")
    if report["verdict"] == "PASS":
        print("\nA PASS promotes nothing. To approve this ingest, a person reviews the report and sets, in "
              "governance/providers/fmp-datasets.toml:")
        print(f'    gate_report = "{report["ingest"]}/_gate_report.json"')
        print(f'    gate_report_sha256 = "{report["report_sha256"]}"')
        print("    plus trust_state, approved_by and approved_on.")
    return 0 if report["verdict"] == "PASS" else 2


def cmd_registry(adapter: fmp.FmpAdapter) -> int:
    entries = adapter.registry()
    print(f"{'dataset':34s} {'trust_state':14s} {'eligible':9s} {'approved_by':16s} {'approved_on':11s} curator")
    for name in sorted(adapter.catalog()):
        entry = entries.get(name)
        curator = "yes" if name in adapter.curators else "-"
        if entry is None:
            print(f"{name:34s} {'(no entry)':14s} {'-':9s} {'-':16s} {'-':11s} {curator}")
            continue
        approved_on = entry.approved_on.isoformat() if entry.approved_on else "-"
        print(f"{name:34s} {entry.trust_state:14s} {'yes' if entry.backtest_eligible else 'no':9s} "
              f"{entry.approved_by or '-':16s} {approved_on:11s} {curator}")
    return 0


def cmd_promote(adapter: fmp.FmpAdapter, args: argparse.Namespace) -> int:
    ingest_dir = _ingest_dir(adapter, args)
    build = adapter.promote(args.dataset, ingest_dir)
    state = "already existed — nothing was written" if build["already_existed"] else "written"
    print(f"Build          {build['build_id']}  ({state})")
    print(f"Table          {build['lake']}/{build['table']}  schema v{build['schema_version']}")
    print(f"Rows           {build['rows']} in {len(build['files'])} file(s)")
    print(f"Approved by    {build['approval']['approved_by']} on {build['approval']['approved_on']} "
          f"({build['approval']['trust_state']}, backtest_eligible={build['approval']['backtest_eligible']})")
    print(f"Directory      {build['build_dir']}")
    print("Next: snapshot it, so a run can pin exactly these files.")
    return 0


def cmd_snapshot(adapter: fmp.FmpAdapter, args: argparse.Namespace) -> int:
    manifest = adapter.snapshot(args.dataset, args.build)
    print(f"Snapshot       {manifest['snapshot_id']}  ({manifest['n_files']} files)")
    print(f"Scope          {manifest['scope']}")
    return 0


def _usage_table(heading: str, label: str, rows: list[dict[str, Any]], *, span: bool = False) -> None:
    print(f"\n{heading}")
    if not rows:
        print("  (none)")
        return
    print(f"  {label:40s} {'calls':>7s} {'decoded':>12s} {'wire':>12s}" + ("  first -> last (UTC)" if span else ""))
    for row in rows:
        tail = f"  {row['first_utc']} -> {row['last_utc']}" if span else ""
        print(f"  {row[label]:40s} {row['calls']:>7d} {format_bytes(row['decoded_bytes']):>12s} "
              f"{format_bytes(row['wire_bytes']):>12s}{tail}")


def cmd_usage(adapter: fmp.FmpAdapter, args: argparse.Namespace) -> int:
    """Report the usage ledger. Reads the ledger only: no network, no key, nothing written."""
    report = adapter.ledger.summary(days=args.days, ceiling_bytes=adapter.ceiling_bytes,
                                    allowance_bytes=fmp.BANDWIDTH_ALLOWANCE_BYTES)
    if args.json:
        print(json.dumps(report, indent=2, sort_keys=True))
        return 0
    totals, ceiling = report["totals"], report["ceiling"]
    print(f"Window         trailing {report['window_days']} days: {report['window_start_utc']} -> "
          f"{report['now_utc']} (UTC)")
    print(f"Ledger         {adapter.ledger.path}")
    print(f"               {report['entries_in_ledger']} entries, first {report['first_entry_utc'] or '-'}, "
          f"last {report['last_entry_utc'] or '-'}")
    print(f"Totals         {totals['calls']} calls, {format_bytes(totals['decoded_bytes'])} decoded, "
          f"{format_bytes(totals['wire_bytes'])} on the wire")
    print(f"Ceiling        {ceiling['used_fraction']:.2%} of {format_bytes(ceiling['ceiling_bytes'])} used "
          f"({format_bytes(ceiling['decoded_bytes'])} decoded in the trailing {ceiling['window_days']} days), "
          f"{format_bytes(ceiling['remaining_bytes'])} remaining")
    print(f"Allowance      {ceiling['allowance_used_fraction']:.2%} of the published "
          f"{format_bytes(ceiling['allowance_bytes'])}, {format_bytes(ceiling['allowance_remaining_bytes'])} remaining")
    _usage_table("By dataset", "dataset", report["by_dataset"])
    _usage_table("By day (UTC)", "date", report["by_day"])
    _usage_table(f"Top jobs by decoded bytes ({len(report['by_job'])} of {report['jobs_in_window']})",
                 "job_id", report["by_job"], span=True)
    not_200 = {status: n for status, n in report["by_status"].items() if status != "200"}
    detail = f" ({', '.join(f'{status}: {n}' for status, n in not_200.items())})" if not_200 else ""
    print(f"\nResponses      {sum(not_200.values())} not 200{detail}, {report['truncated']} truncated, "
          f"of {totals['calls']} calls")
    print("Note           these figures are OUR ledger's (decoded bytes): FMP returns no usage headers, and the "
          "first probe's 125 MB (2026-12-21) predates the ledger and is not counted here.")
    return 0


def cmd_refresh_plan(adapter: fmp.FmpAdapter, args: argparse.Namespace) -> int:
    """Print what is due for a refresh and the fetch commands. No network, no key, never fetches."""
    as_of = date.fromisoformat(args.as_of) if args.as_of else fmp.today_utc()
    universes = {key: _REPO / rel for key, rel in refresh.UNIVERSE_FILES.items()}
    for key, value in (("us", args.us_universe), ("in", args.in_universe),
                       ("in_statements", args.in_statements_universe)):
        if value:
            universes[key] = Path(value)
    plan = refresh.plan_refresh(
        adapter, as_of=as_of, repo_root=_REPO, datasets=[args.dataset] if args.dataset else None,
        universe_files=universes, symbols_out=Path(args.symbols_out) if args.symbols_out else None,
        forbidden_out=[fmp.DATA_ROOT, adapter.landing_root])
    if args.json:
        print(json.dumps(plan.to_json(), indent=2, sort_keys=True))
        return 0
    print(f"Refresh plan   as of {plan.as_of} (UTC). No request is made and no key is read.")
    print(f"Landing area   {plan.landing_root}")
    if plan.running_job:
        print(f"Running        a fetch holds the lock (job {plan.running_job!r}); its ingest may be partial")
    print(f"\n{'dataset':38s} {'cadence':9s} {'last ingest':11s} {'status':14s} detail")
    for item in plan.items:
        print(f"{item.dataset:38s} {item.cadence:9s} {item.last_ingest or '-':11s} {item.status:14s} {item.detail}")
    resumes = [c for i in plan.items if i.status == "INCOMPLETE" for c in i.commands]
    if resumes:
        print("\nResume first (unfinished ingests; datasets with a scope need their original flags too):")
        for cmd in resumes:
            print(f"  {cmd.text}")
    cmds = plan.due_commands
    if cmds:
        print("\nCommands for what is due. Each is shown WITHOUT --yes: run it to read the plan, then add --yes.")
        for cmd in cmds:
            print(f"\n# {cmd.dataset}: {cmd.purpose}  (est {cmd.est_calls} calls, "
                  f"{format_bytes(cmd.est_decoded_bytes)} decoded)")
            print(cmd.text)
        est = sum(c.est_decoded_bytes for c in cmds)
        trailing = adapter.ledger.trailing()
        print(f"\nTotal          {len(cmds)} command(s), est {sum(c.est_calls for c in cmds)} calls, "
              f"{format_bytes(est)} decoded   [ESTIMATE]")
        print(f"Usage          trailing {trailing.window_days} days: {format_bytes(trailing.decoded_bytes)}; "
              f"after all of these {format_bytes(trailing.decoded_bytes + est)}, ceiling "
              f"{format_bytes(adapter.ceiling_bytes)}")
        print("After fetching validate each new ingest. A new ingest is not approved by an earlier approval: "
              "it needs its own gate report and its own registry entry before promote.")
    else:
        print("\nNothing is due.")
    print("\nREFRESH PLAN ONLY — nothing was fetched and nothing under backtest-data was written.")
    return 0


def main(argv: list[str] | None = None, *,
         adapter_factory: Callable[..., fmp.FmpAdapter] = fmp.FmpAdapter) -> int:
    try:
        return _main(argv, adapter_factory=adapter_factory)
    finally:
        eviction.allow_downloads(False)  # --hydrate applies to this command only


def _main(argv: list[str] | None = None, *,
         adapter_factory: Callable[..., fmp.FmpAdapter] = fmp.FmpAdapter) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    sub = ap.add_subparsers(dest="command", required=True)
    sub.add_parser("datasets", help="list the catalog")
    for name in ("plan", "fetch"):
        p = sub.add_parser(name, help="estimate a job" if name == "plan" else "run a job (needs --yes)")
        p.add_argument("--dataset", required=True)
        p.add_argument("--symbols", help="comma-separated symbols")
        p.add_argument("--symbols-file", help="file with one symbol per line (# comments allowed)")
        p.add_argument("--set", action="append", metavar="KEY=V1,V2", help="values for a scope key; repeatable")
        p.add_argument("--max-calls", type=int)
        p.add_argument("--max-mb", type=float)
        p.add_argument("--ingest-date", help="YYYY-MM-DD; default today (UTC). Use it to resume an older job")
        p.add_argument("--ceiling-gb", type=float, help="trailing-usage ceiling; default half the allowance")
        p.add_argument("--landing-root", help=argparse.SUPPRESS)  # tests only
        p.add_argument("--ledger", help=argparse.SUPPRESS)  # tests only
        p.add_argument("--trial", metavar="NAME", help="verification pull: land under quarantine/fmp-trials/NAME/")
        p.add_argument("--catalog", metavar="FILE", help="catalog of trial hypotheses (only with --trial)")
        if name == "fetch":
            p.add_argument("--yes", action="store_true", help="actually run the plan")
            p.add_argument("--hydrate", action="store_true",
                           help="on a resume, download iCloud-evicted responses first, instead of stopping with the list")
    helps = {"validate": "check a landed ingest and write its gate report",
             "registry": "show the human approvals",
             "promote": "build an approved ingest into the lake (refuses without approval)",
             "snapshot": "pin a promoted build"}
    for name, text in helps.items():
        p = sub.add_parser(name, help=text)
        if name != "registry":
            p.add_argument("--dataset", required=True)
        if name in ("validate", "promote"):
            p.add_argument("--ingest-date", help="YYYY-MM-DD; default: the latest ingest of the dataset")
        if name == "validate":
            p.add_argument("--trial", metavar="NAME", help="validate a verification pull")
            p.add_argument("--catalog", metavar="FILE", help="catalog of trial hypotheses (only with --trial)")
        if name == "snapshot":
            p.add_argument("--build", help="build id; needed only when several builds exist")
        if name != "registry":
            p.add_argument("--hydrate", action="store_true",
                           help="download iCloud-evicted files this command needs, instead of stopping with the list")
        p.add_argument("--landing-root", help=argparse.SUPPRESS)  # tests only
        p.add_argument("--data-root", help=argparse.SUPPRESS)  # tests only
        p.add_argument("--registry", help=argparse.SUPPRESS)  # tests only
    p = sub.add_parser("usage", help="report the usage ledger (no network, no key)")
    p.add_argument("--days", type=int, help="report the last N days; default the ledger's window (30)")
    p.add_argument("--json", action="store_true", help="print the report as JSON and nothing else")
    p.add_argument("--ceiling-gb", type=float, help="trailing-usage ceiling; default half the allowance")
    p.add_argument("--ledger", help=argparse.SUPPRESS)  # tests only
    p = sub.add_parser("refresh-plan", help="what is due for a refresh, with the fetch commands (never fetches)")
    p.add_argument("--as-of", help="YYYY-MM-DD; default today (UTC)")
    p.add_argument("--dataset", help="only this dataset; default every dataset in the catalog")
    p.add_argument("--symbols-out", metavar="DIR",
                   help="write long symbol lists to files in DIR (outside backtest-data/) for --symbols-file")
    p.add_argument("--us-universe", metavar="FILE", help=f"default {refresh.UNIVERSE_FILES['us']}")
    p.add_argument("--in-universe", metavar="FILE", help=f"default {refresh.UNIVERSE_FILES['in']}")
    p.add_argument("--in-statements-universe", metavar="FILE",
                   help=f"default {refresh.UNIVERSE_FILES['in_statements']}")
    p.add_argument("--json", action="store_true", help="print the plan as JSON and nothing else")
    p.add_argument("--hydrate", action="store_true",
                   help="download iCloud-evicted files this command needs, instead of stopping with the list")
    p.add_argument("--ceiling-gb", type=float, help="trailing-usage ceiling; default half the allowance")
    p.add_argument("--landing-root", help=argparse.SUPPRESS)  # tests only
    p.add_argument("--ledger", help=argparse.SUPPRESS)  # tests only
    args = ap.parse_args(argv)
    eviction.allow_downloads(getattr(args, "hydrate", False))

    kwargs: dict[str, Any] = {}
    if getattr(args, "landing_root", None):
        kwargs["landing_root"] = Path(args.landing_root)
    if getattr(args, "ledger", None):
        kwargs["ledger_path"] = Path(args.ledger)
    if getattr(args, "ceiling_gb", None) is not None:
        kwargs["ceiling_bytes"] = int(args.ceiling_gb * GB)
    if getattr(args, "data_root", None):
        kwargs["data_root"] = Path(args.data_root)
    if getattr(args, "registry", None):
        kwargs["registry_path"] = Path(args.registry)
    trial, trial_catalog = getattr(args, "trial", None), getattr(args, "catalog", None)
    if trial_catalog and not trial:
        print("REFUSED: --catalog is accepted only with --trial; real ingests always use the built-in catalog")
        return 1
    try:
        if trial:
            if any(k in kwargs for k in ("landing_root", "data_root", "registry_path")):
                print("REFUSED: --trial cannot be combined with a redirected landing or data root")
                return 1
            adapter = fmp.trial_adapter(trial, catalog_path=Path(trial_catalog) if trial_catalog else None, **kwargs)
            print(f"TRIAL          {trial}  (verification pull; lands under {fmp.TRIALS_REL}/{trial}/; not promotable)")
        else:
            adapter = adapter_factory(**kwargs)
        if args.command == "datasets":
            return cmd_datasets(adapter)
        if args.command == "validate":
            return cmd_validate(adapter, args)
        if args.command == "registry":
            return cmd_registry(adapter)
        if args.command == "promote":
            return cmd_promote(adapter, args)
        if args.command == "snapshot":
            return cmd_snapshot(adapter, args)
        if args.command == "usage":
            return cmd_usage(adapter, args)
        if args.command == "refresh-plan":
            return cmd_refresh_plan(adapter, args)
        return cmd_plan_or_fetch(adapter, args, do_fetch=args.command == "fetch")
    except ProviderError as exc:  # config errors, refusals, lock held, ledger unreadable, gate said no
        print(f"REFUSED: {exc}")
        return 1
    except ValueError as exc:  # a malformed --ingest-date
        print(f"REFUSED: {exc}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
