#!/usr/bin/env python3
"""Promote every approved FMP dataset into the lake, in dependency order.

    plan     what would run: each dataset's latest ingest, its gate verdict and its approval.
             Reads the registry and the gate reports only; writes nothing.
    run      promote, in order (below), every dataset the registry approves; refused ones are
             reported and skipped, never forced. ``--snapshot`` pins every build it ends on.
    stage-rehearsal-root DIR
             a SCRATCH data root for a dress rehearsal: copies of the instrument master and the
             promoted FMP profiles. The quarantine is read from where it is.
    rehearsal-registry --data-root DIR --out FILE
             a SCRATCH registry that marks every latest PASS gate report as approved by
             "DRESS REHEARSAL - not an approval", so ``run`` can be tried end to end. It is
             refused for the real registry, and ``run`` refuses it against the real data folder.

Order (each step uses the newest instrument-master build in the data root at that moment):

    1. reference   delisted_companies, symbol_changes, sp500_constituent, sp500_constituent_history
                   (membership mapped with the base instrument master)
    2. instruments the US extension of the instrument master (``instrument_us.build``) from the
                   base build and the step-1 builds
    3. remap       sp500_constituent_history again, now mapped with the extension
    4. data        corporate actions, earnings, fundamentals and prices

This never approves anything. The real registry (governance/providers/fmp-datasets.toml) is
edited by a person only; ``run`` against it promotes exactly what that person approved.

Interpreter: the research one (pyarrow, and ``qe`` for snapshots), e.g.
    ~/.pyenv/versions/3.11.8/bin/python scripts/backtest/fmp_build_all.py plan
"""

from __future__ import annotations

import argparse
from datetime import UTC, date, datetime
import json
from pathlib import Path
import shutil
import sys
import tomllib
from typing import Any

_REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_REPO / "services"))
sys.path.insert(1, str(_REPO))

from backtesting import eviction  # noqa: E402
from backtesting import instrument_master as im  # noqa: E402
from backtesting.providers import fmp  # noqa: E402
from backtesting.providers.fmp.curators import (  # noqa: E402
    PROFILE_BULK,
    all_curators,
    curator_names,
)
from backtesting.providers.registry import (  # noqa: E402
    REHEARSAL_APPROVER,
    PromotionRefused,
    RegistryError,
    load_registry,
)
from backtesting.providers.validate import PASS, REPORT_JSON, load_report  # noqa: E402

REFERENCE = ("delisted_companies", "symbol_changes", "sp500_constituent", "sp500_constituent_history")
MEMBERSHIP = "sp500_constituent_history"
_INDIAN_FUNDAMENTALS = ("income_statement_in", "balance_sheet_statement_in", "cash_flow_statement_in",
                        "income_statement_bulk")
COPIED_TABLES = (im.TABLE, "reference/fmp_profiles")


class Refused(Exception):
    """The command will not run with these arguments. Nothing was written."""


# ── order ─────────────────────────────────────────────────────────────────────
def data_datasets() -> list[str]:
    """Step 4: every curated dataset that is not profile_bulk or a step-1 table, grouped by kind."""
    names = curator_names() - {PROFILE_BULK, *REFERENCE}

    def rank(name: str) -> tuple[int, str]:
        if name in ("splits", "dividends", "splits_in", "dividends_in", "earnings"):
            return 0, name
        if "statement" in name:
            return 1, name
        return 2, name

    return sorted(names, key=rank)


# ── guards ────────────────────────────────────────────────────────────────────
def _is_real_root(path: Path) -> bool:
    real = fmp.DATA_ROOT.resolve()
    resolved = Path(path).resolve()
    return resolved == real or resolved.is_relative_to(real)


def _is_real_registry(path: Path) -> bool:
    return Path(path).resolve() == fmp.REGISTRY_PATH.resolve()


def _registry_is_rehearsal(path: Path) -> bool:
    try:
        raw = tomllib.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError):
        return False
    return any(isinstance(t, dict) and t.get("approved_by") == REHEARSAL_APPROVER
               for t in (raw.get("datasets") or {}).values())


def check_roots(data_root: Path, registry: Path) -> str:
    """'real' or 'rehearsal'. Refuses any mix that could put rehearsal approvals into the real lake."""
    real_root, real_reg = _is_real_root(data_root), _is_real_registry(registry)
    if real_root and not real_reg:
        raise Refused(f"the real data folder is promoted into only under the real registry "
                      f"({fmp.REGISTRY_PATH}); {registry} is not it")
    if real_root and _registry_is_rehearsal(registry):
        raise Refused("the registry carries dress-rehearsal approvals; it is never used with the real data folder")
    if real_reg and _registry_is_rehearsal(registry):
        raise Refused(f"{registry} carries dress-rehearsal approvals: restore it from git before anything else")
    return "real" if real_root else "rehearsal"


# ── helpers ───────────────────────────────────────────────────────────────────
def adapter(data_root: Path, registry: Path, *, instruments_build: str | None = None,
            curators: Any = None, rehearsal: bool = False) -> fmp.FmpAdapter:
    if curators is None:
        from backtesting.instrument_resolver import InstrumentResolver

        curators = all_curators(InstrumentResolver.from_lake(data_root, instruments_build))
    return fmp.FmpAdapter(data_root=data_root, registry_path=registry, curators=curators, allow_rehearsal=rehearsal)


def newest_instruments(data_root: Path, *, schema: int | None = None) -> dict[str, Any] | None:
    builds = [b for b in im.list_builds(data_root) if schema is None or b.get("schema_version") == schema]
    return builds[-1] if builds else None


def latest_ingest(a: fmp.FmpAdapter, dataset: str) -> Path | None:
    try:
        return a.latest_ingest_dir(dataset)
    except fmp.ProviderConfigError:
        return None


def describe(a: fmp.FmpAdapter, dataset: str, registry: dict[str, Any]) -> dict[str, Any]:
    ingest = latest_ingest(a, dataset)
    out: dict[str, Any] = {"dataset": dataset, "ingest": None, "verdict": None, "report_sha256": None,
                           "approved": False, "trust_state": None}
    entry = registry.get(dataset)
    if entry is not None:
        out["trust_state"] = entry.trust_state
    if ingest is None:
        return out
    out["ingest"] = a.ingest_ref(ingest)
    loaded = load_report(ingest)
    if loaded is not None:
        report, sha = loaded
        out["verdict"], out["report_sha256"] = report.get("verdict"), sha
        out["approved"] = bool(entry and entry.promotable and entry.gate_report == f"{out['ingest']}/{REPORT_JSON}"
                               and entry.gate_report_sha256 == sha)
    return out


# ── plan ──────────────────────────────────────────────────────────────────────
def plan(data_root: Path, registry_path: Path) -> list[dict[str, Any]]:
    a = fmp.FmpAdapter(data_root=data_root, registry_path=registry_path)
    registry = load_registry(registry_path, known_datasets=set(a.catalog()))
    rows = []
    for step, names in (("1 reference", REFERENCE), ("4 data", data_datasets())):
        for name in names:
            rows.append({"step": step} | describe(a, name, registry))
    return rows


def print_plan(rows: list[dict[str, Any]]) -> None:
    print(f"{'step':12s} {'dataset':34s} {'ingest':12s} {'verdict':8s} {'approved':9s} trust_state")
    for r in rows:
        day = (r["ingest"] or "").rsplit("=", 1)[-1] or "-"
        print(f"{r['step']:12s} {r['dataset']:34s} {day:12s} {r['verdict'] or '-':8s} "
              f"{'yes' if r['approved'] else 'no':9s} {r['trust_state'] or '(no entry)'}")
    print("\nStep 2 (US instrument extension) and step 3 (membership remap) run after step 1 when "
          f"{MEMBERSHIP} and its evidence tables are promoted.")


# ── run ───────────────────────────────────────────────────────────────────────
def _promote(a: fmp.FmpAdapter, dataset: str) -> dict[str, Any]:
    ingest = latest_ingest(a, dataset)
    if ingest is None:
        return {"dataset": dataset, "outcome": "not fetched"}
    try:
        meta = a.promote(dataset, ingest)
    except (PromotionRefused, RegistryError) as exc:  # the gate said no: reported, the next dataset runs
        return {"dataset": dataset, "ingest": a.ingest_ref(ingest), "outcome": "refused",
                "error": f"{type(exc).__name__}: {exc}"}
    except Exception as exc:  # a defect (curator, schema rule …), not a refusal: reported as an error
        return {"dataset": dataset, "ingest": a.ingest_ref(ingest), "outcome": "error",
                "error": f"{type(exc).__name__}: {exc}"}
    return {"dataset": dataset, "ingest": a.ingest_ref(ingest),
            "outcome": "already existed" if meta.get("already_existed") else "promoted",
            "build_id": meta["build_id"], "rows": meta.get("rows"), "table": f"{meta['lake']}/{meta['table']}",
            "curator_version": meta.get("curator_version"), "trust_state": meta["approval"]["trust_state"]}


def _build_of(results: list[dict[str, Any]], dataset: str) -> str | None:
    hit = [r for r in results if r["dataset"] == dataset and r.get("build_id")]
    return hit[-1]["build_id"] if hit else None


def run(data_root: Path, registry_path: Path, *, snapshot: bool) -> dict[str, Any]:
    mode = check_roots(data_root, registry_path)
    started = datetime.now(UTC).isoformat(timespec="seconds")
    base = newest_instruments(data_root, schema=im.SCHEMA_VERSION)
    if base is None:
        raise Refused(f"no schema-{im.SCHEMA_VERSION} instrument-master build under {data_root}")
    steps: dict[str, Any] = {"mode": mode, "placeholder_approvals": _registry_is_rehearsal(registry_path), "started_utc": started, "data_root": str(data_root),
                             "registry": str(registry_path), "base_instruments": base["build_id"]}

    # 1. reference tables, membership mapped with the base build
    rehearsal = mode == "rehearsal" and _registry_is_rehearsal(registry_path)
    a1 = adapter(data_root, registry_path, instruments_build=base["build_id"], rehearsal=rehearsal)
    step1 = [_promote(a1, d) for d in REFERENCE]
    steps["reference"] = step1

    # 2. US extension
    profiles = fmp.FmpAdapter(data_root=data_root, registry_path=registry_path).builds(PROFILE_BULK)
    ext: dict[str, Any] = {"outcome": "skipped"}
    needed = {d: _build_of(step1, d) for d in REFERENCE}
    if all(needed.values()) and profiles:
        from backtesting import instrument_us as us

        sources = us.ReferenceSources(profiles=profiles[-1]["build_id"], delisted=needed["delisted_companies"],
                                      symbol_changes=needed["symbol_changes"], membership=needed[MEMBERSHIP],
                                      current=needed["sp500_constituent"])
        try:
            meta = us.build(data_root, base["build_id"], sources)
            ext = {"outcome": "already existed" if meta.get("already_existed") else "built",
                   "build_id": meta["build_id"], "rows": meta.get("rows"),
                   "references": {k: getattr(sources, k) for k in ("profiles", "delisted", "symbol_changes",
                                                                   "membership", "current")}}
        except Exception as exc:
            ext = {"outcome": "failed", "error": f"{type(exc).__name__}: {exc}"}
    else:
        missing = [d for d, b in needed.items() if not b] + ([] if profiles else [PROFILE_BULK])
        ext["reason"] = f"not promoted: {missing}"
    steps["instruments"] = ext

    # 3. membership remapped with the extension
    resolver_build = ext.get("build_id") or base["build_id"]
    steps["resolver_build"] = resolver_build
    a3 = adapter(data_root, registry_path, instruments_build=resolver_build, rehearsal=rehearsal)
    steps["remap"] = [_promote(a3, MEMBERSHIP)] if ext.get("build_id") else []

    # 4. everything else
    steps["data"] = [_promote(a3, d) for d in data_datasets()]

    # snapshots of the builds this run ends on
    if snapshot:
        snaps = []
        finals = [r for r in step1 if r["dataset"] != MEMBERSHIP] + (steps["remap"] or
                                                                     [r for r in step1 if r["dataset"] == MEMBERSHIP])
        for r in finals + steps["data"]:
            if not r.get("build_id"):
                continue
            try:
                snap = a3.snapshot(r["dataset"], r["build_id"])
                snaps.append({"dataset": r["dataset"], "build_id": r["build_id"], "snapshot_id": snap["snapshot_id"]})
            except Exception as exc:
                snaps.append({"dataset": r["dataset"], "build_id": r["build_id"],
                              "error": f"{type(exc).__name__}: {exc}"})
        if ext.get("build_id"):
            try:
                snap = im.snapshot(data_root, ext["build_id"])
                snaps.append({"dataset": "instruments (US extension)", "build_id": ext["build_id"],
                              "snapshot_id": snap["snapshot_id"]})
            except Exception as exc:
                snaps.append({"dataset": "instruments (US extension)", "build_id": ext["build_id"],
                              "error": f"{type(exc).__name__}: {exc}"})
        steps["snapshots"] = snaps
    steps["finished_utc"] = datetime.now(UTC).isoformat(timespec="seconds")
    return steps


def render(result: dict[str, Any]) -> str:
    lines = [f"# FMP build-all — {result['mode'].upper()}", "",
             f"- Data root: `{result['data_root']}`", f"- Registry: `{result['registry']}`",
             f"- Base instrument master: `{result['base_instruments']}`; symbols in step 4 mapped with "
             f"`{result['resolver_build']}`", f"- {result['started_utc']} → {result['finished_utc']}", ""]
    if result.get("placeholder_approvals"):
        lines += ["**Dress rehearsal.** Every approval used here is a placeholder in a scratch registry. "
                  "Nothing below is approved and nothing was written to the real lake.", ""]
    elif result["mode"] == "rehearsal":
        lines += ["**Scratch data root.** Nothing was written to the real lake.", ""]
    lines += ["| step | dataset | outcome | build | rows | detail |", "|---|---|---|---|---|---|"]
    for step in ("reference", "remap", "data"):
        for r in result.get(step, []):
            detail = r.get("error") or r.get("table") or ""
            lines.append(f"| {step} | {r['dataset']} | {r['outcome']} | {r.get('build_id') or ''} | "
                         f"{r.get('rows') if r.get('rows') is not None else ''} | {detail.replace('|', '/')[:300]} |")
    ext = result["instruments"]
    lines += ["", f"**US instrument extension:** {ext['outcome']} {ext.get('build_id') or ''} "
                  f"{ext.get('rows') or ''} {ext.get('error') or ext.get('reason') or ''}"]
    if result.get("snapshots"):
        lines += ["", "| snapshot of | build | snapshot id |", "|---|---|---|"]
        for s in result["snapshots"]:
            lines.append(f"| {s['dataset']} | {s['build_id']} | {s.get('snapshot_id') or s.get('error')} |")
    return "\n".join(lines) + "\n"


# ── rehearsal set-up ──────────────────────────────────────────────────────────
def stage_rehearsal_root(dest: Path) -> list[str]:
    if _is_real_root(dest):
        raise Refused("a rehearsal root must be outside the repository's data folder")
    if dest.exists() and any(dest.iterdir()):
        raise Refused(f"{dest} is not empty; give a new folder")
    copied = []
    for table in COPIED_TABLES:
        src = fmp.DATA_ROOT / "lake" / table
        if not src.is_dir():
            continue
        files = [p for p in src.rglob("*") if p.is_file()]
        eviction.require_local(files, root=fmp.DATA_ROOT, download_flag="--hydrate")
        shutil.copytree(src, dest / "lake" / table)
        copied.append(f"lake/{table} ({len(files)} files)")
    return copied


def rehearsal_registry(data_root: Path, out: Path) -> list[str]:
    if _is_real_registry(out) or out.resolve().is_relative_to((_REPO / "governance").resolve()):
        raise Refused("a rehearsal registry is never written in governance/")
    if out.exists():
        raise Refused(f"{out} exists; give a new file")
    a = fmp.FmpAdapter(data_root=data_root, registry_path=out)
    lines = ["# DRESS REHEARSAL registry - placeholder approvals. NEVER copy any of this into", "#",
             "# governance/providers/fmp-datasets.toml: no person approved these reports.",
             "schema_version = 1", 'provider = "fmp"', ""]
    approved = []
    real = load_registry(fmp.REGISTRY_PATH, known_datasets=set(a.catalog()))
    for dataset in sorted(curator_names()):
        if dataset == PROFILE_BULK:  # copy the real, human approval as it stands
            entry = real.get(PROFILE_BULK)
            if entry is None or not entry.promotable:
                continue
            lines += [f"[datasets.{dataset}]", f'trust_state = "{entry.trust_state}"', "backtest_eligible = false",
                      f"eligibility_note = {json.dumps(entry.eligibility_note)}",
                      f'gate_report = "{entry.gate_report}"', f'gate_report_sha256 = "{entry.gate_report_sha256}"',
                      f"approved_by = {json.dumps(entry.approved_by)}", f"approved_on = {entry.approved_on}", ""]
            continue
        ingest = latest_ingest(a, dataset)
        loaded = load_report(ingest) if ingest else None
        if not loaded or loaded[0].get("verdict") != PASS:
            continue
        state = "RESEARCH_ONLY" if dataset in _INDIAN_FUNDAMENTALS else "PROMOTED"
        lines += [f"[datasets.{dataset}]", f'trust_state = "{state}"', "backtest_eligible = false",
                  'eligibility_note = "Dress rehearsal only."',
                  f'gate_report = "{a.ingest_ref(ingest)}/{REPORT_JSON}"', f'gate_report_sha256 = "{loaded[1]}"',
                  f'approved_by = "{REHEARSAL_APPROVER}"', f"approved_on = {date.today().isoformat()}", ""]
        approved.append(dataset)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(lines), encoding="utf-8")
    load_registry(out, known_datasets=set(a.catalog()))  # it must parse like the real one
    return approved


# ── CLI ───────────────────────────────────────────────────────────────────────
def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = p.add_subparsers(dest="command", required=True)
    for name in ("plan", "run"):
        s = sub.add_parser(name)
        s.add_argument("--data-root", default=str(fmp.DATA_ROOT))
        s.add_argument("--registry", default=str(fmp.REGISTRY_PATH))
        s.add_argument("--json", action="store_true")
        if name == "run":
            s.add_argument("--snapshot", action="store_true", help="snapshot every build the run ends on")
            s.add_argument("--out", help="also write the report as markdown to this file")
            s.add_argument("--hydrate", action="store_true", help="download iCloud-evicted inputs first")
    s = sub.add_parser("stage-rehearsal-root")
    s.add_argument("dest")
    s.add_argument("--hydrate", action="store_true")
    s = sub.add_parser("rehearsal-registry")
    s.add_argument("--data-root", required=True)
    s.add_argument("--out", required=True)
    args = p.parse_args(argv)
    eviction.allow_downloads(bool(getattr(args, "hydrate", False)))
    try:
        if args.command == "plan":
            rows = plan(Path(args.data_root), Path(args.registry))
            print(json.dumps(rows, indent=2) if args.json else "", end="")
            if not args.json:
                print_plan(rows)
        elif args.command == "run":
            result = run(Path(args.data_root), Path(args.registry), snapshot=args.snapshot)
            text = render(result)
            if args.out:
                Path(args.out).parent.mkdir(parents=True, exist_ok=True)
                Path(args.out).write_text(text, encoding="utf-8")
            print(json.dumps(result, indent=2, default=str) if args.json else text)
            outcomes = [r["outcome"] for s in ("reference", "remap", "data") for r in result.get(s, [])]
            return 3 if "error" in outcomes else 2 if "refused" in outcomes else 0
        elif args.command == "stage-rehearsal-root":
            for line in stage_rehearsal_root(Path(args.dest)):
                print(f"copied {line}")
        else:
            for name in rehearsal_registry(Path(args.data_root), Path(args.out)):
                print(f"placeholder approval: {name}")
        return 0
    except Refused as exc:
        print(f"REFUSED: {exc}")
        return 1
    finally:
        eviction.allow_downloads(False)


if __name__ == "__main__":
    raise SystemExit(main())
