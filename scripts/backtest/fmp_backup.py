#!/usr/bin/env python3
"""Offline backup of raw FMP data (story E17-S4).

    python3 scripts/backtest/fmp_backup.py backup --dest DIR [--include-trials] [--hydrate]
    python3 scripts/backtest/fmp_backup.py verify --dest DIR [--backup ID]

Why: raw FMP responses cannot be rebuilt. A re-pull returns today's view, not the view of the
day it was taken (docs/fmp/12 section 7). iCloud sync is not a backup: it mirrors deletions and
evicts file contents. DIR is a destination the operator chooses: an external disk or another
folder that iCloud does not sync.

What is copied, into DIR/quantembrace-fmp-backup/ with the same relative paths:
    backtest-data/quarantine/fmp/            every ingest: responses, manifests, run summaries, gate reports
    backtest-data/quarantine/fmp-trials/     only with --include-trials (verification pulls)
    governance/providers/fmp-usage.jsonl     the usage ledger
    governance/providers/fmp-datasets.toml   the registry of human approvals

Rules:
    * write-once: a file already in the backup with the same SHA-256 is skipped; a file not there is
      copied (temporary name, fsync, rename, re-hashed) and made read-only; NOTHING is overwritten
    * a file that legitimately grows or is rewritten (_manifest.jsonl, _runs.jsonl, _summary.json, gate
      reports, the ledger, the registry) and differs from the copy already in the backup is stored beside
      it as <name>.backup-<ID>; both versions are kept
    * any other file that differs (a stored response) is a CONFLICT: it is not copied, it is listed, and
      the command exits 2. A response never changes, so one side is damaged: investigate before anything else
    * every run writes a manifest DIR/quantembrace-fmp-backup/_backups/backup=<ID>.json (SHA-256 and size
      of every file, where it is in the backup, and what was done) and a .sha256 file for that manifest
    * refuses a destination that does not exist, or lies inside the repository, inside backtest-data/, or
      inside a folder iCloud syncs (~/Documents, ~/Desktop, ~/Library/Mobile Documents, ~/Library/CloudStorage)
    * refuses while a fetch holds backtest-data/quarantine/fmp/.ingest.lock (its ingest is still changing)
    * stops with a list, having copied nothing, if iCloud has evicted a source file; --hydrate downloads
      exactly those files first (one `brctl download` per file)
    * refuses when the destination has less free space than the bytes to copy plus 10%

verify re-hashes every file every manifest names (or one, with --backup ID) and lists files in the
backup that no manifest names. It reads the destination only.

Exit codes: 0 done · 2 conflicts (backup) or a missing/changed file (verify) · 1 refused.
Restore is a manual copy back using the latest manifest; a restore command is [PLANNED — not yet implemented].

No network, no key, no broker, no lake writes. Writes only under DIR. Standard library only.
"""

from __future__ import annotations

import argparse
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
import hashlib
import json
import os
from pathlib import Path
import shutil
import sys
from typing import Any

_REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_REPO / "services"))

from backtesting import eviction  # noqa: E402
from backtesting.providers.base import ProviderError  # noqa: E402

BACKUP_DIRNAME = "quantembrace-fmp-backup"
MANIFESTS_DIRNAME = "_backups"
LANDING_REL = "quarantine/fmp"
TRIALS_REL = "quarantine/fmp-trials"
LOCK_NAME = ".ingest.lock"
GOVERNANCE_FILES = ("governance/providers/fmp-usage.jsonl", "governance/providers/fmp-datasets.toml")
# Files that legitimately change after they are first written: kept as a second version, never overwritten.
VERSIONED_NAMES = frozenset({"_manifest.jsonl", "_runs.jsonl", "_summary.json", "_gate_report.json",
                             "_gate_report.md", "fmp-usage.jsonl", "fmp-datasets.toml"})
SKIPPED_NAMES = frozenset({".DS_Store"})
CHUNK = 1 << 20
SPACE_MARGIN = 1.10


class BackupRefused(ProviderError):
    """Nothing was copied."""


def synced_roots(home: Path | None = None) -> list[Path]:
    """Folders iCloud syncs on this machine (Desktop & Documents sync is on: lake files get evicted)."""
    home = Path(home) if home else Path.home()
    return [home / "Documents", home / "Desktop", home / "Library" / "Mobile Documents",
            home / "Library" / "CloudStorage"]


def _inside(path: Path, root: Path) -> bool:
    path, root = Path(path).resolve(), Path(root).resolve()
    return path == root or path.is_relative_to(root)


def check_destination(dest: Path, *, repo_root: Path, data_root: Path, synced: Sequence[Path]) -> Path:
    """The backup root inside ``dest``. Raises ``BackupRefused`` for an unsafe destination."""
    dest = Path(dest).expanduser()
    if not dest.is_dir():
        raise BackupRefused(f"the destination {dest} does not exist or is not a directory; create it or "
                            "mount the disk first (nothing is created for you, so a typo cannot fill the "
                            "internal disk)")
    if _inside(dest, data_root):
        raise BackupRefused(f"the destination {dest} is inside backtest-data/; a backup must be elsewhere")
    if _inside(dest, repo_root):
        raise BackupRefused(f"the destination {dest} is inside the repository; choose an external disk or a "
                            "folder outside it")
    for root in synced:
        if _inside(dest, root):
            raise BackupRefused(f"the destination {dest} is inside {root}, which iCloud syncs; a synced copy is "
                                "not an offline backup (it mirrors deletions and can be evicted)")
    return dest.resolve() / BACKUP_DIRNAME


def collect_sources(*, repo_root: Path, data_root: Path,
                    include_trials: bool) -> tuple[list[tuple[Path, str]], list[str]]:
    """``(source file, path relative to the backup root)`` for every file to back up, and skipped names."""
    landing = Path(data_root) / LANDING_REL
    if (landing / LOCK_NAME).exists():
        raise BackupRefused(f"a fetch holds {landing / LOCK_NAME}; its ingest is still changing. Back up "
                            "after it ends")
    roots = [(landing, LANDING_REL)]
    if include_trials:
        roots.append((Path(data_root) / TRIALS_REL, TRIALS_REL))
    files: list[tuple[Path, str]] = []
    skipped: list[str] = []
    for root, rel in roots:
        if not root.is_dir():
            if rel == LANDING_REL:
                raise BackupRefused(f"no landing area at {root}; nothing to back up")
            continue
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames.sort()
            for name in sorted(filenames):
                path = Path(dirpath) / name
                rel_path = f"{rel}/{path.relative_to(root).as_posix()}"
                if name in SKIPPED_NAMES or name.endswith(".tmp") or name == LOCK_NAME:
                    skipped.append(rel_path)
                    continue
                files.append((path, rel_path))
    for rel in GOVERNANCE_FILES:
        path = Path(repo_root) / rel
        if path.is_file():
            files.append((path, rel))
        else:
            skipped.append(f"{rel} (not found)")
    return files, skipped


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        while block := fh.read(CHUNK):
            digest.update(block)
    return digest.hexdigest()


def _copy_once(src: Path, dst: Path) -> str:
    """Copy to a new file (never over an existing one), fsync, rename, re-hash, make read-only."""
    if dst.exists():
        raise BackupRefused(f"{dst} appeared during the backup; it was left untouched")
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_name(dst.name + ".partial")
    digest = hashlib.sha256()
    with open(src, "rb") as fin, open(tmp, "xb") as fout:
        while block := fin.read(CHUNK):
            digest.update(block)
            fout.write(block)
        fout.flush()
        os.fsync(fout.fileno())
    if dst.exists():
        tmp.unlink()
        raise BackupRefused(f"{dst} appeared during the backup; it was left untouched")
    os.rename(tmp, dst)
    written = sha256_file(dst)
    if written != digest.hexdigest():
        raise BackupRefused(f"{dst} does not read back as written (SHA-256 differs); the destination may be "
                            "failing. It was left in place for inspection")
    os.chmod(dst, 0o444)
    return written


def _atomic_new(path: Path, data: bytes) -> None:
    if path.exists():
        raise BackupRefused(f"{path} already exists; it was left untouched")
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".partial")
    with open(tmp, "xb") as fh:
        fh.write(data)
        fh.flush()
        os.fsync(fh.fileno())
    os.rename(tmp, path)
    os.chmod(path, 0o444)


def backup(dest: Path, *, repo_root: Path = _REPO, data_root: Path | None = None,
           synced: Sequence[Path] | None = None, include_trials: bool = False,
           clock: Callable[[], datetime] = lambda: datetime.now(UTC),
           free_bytes: Callable[[Path], int] = lambda p: shutil.disk_usage(p).free) -> dict[str, Any]:
    data_root = Path(data_root) if data_root else Path(repo_root) / "backtest-data"
    backup_root = check_destination(dest, repo_root=repo_root, data_root=data_root,
                                    synced=synced_roots() if synced is None else synced)
    files, skipped = collect_sources(repo_root=repo_root, data_root=data_root, include_trials=include_trials)
    # Stop with the list before opening anything iCloud has evicted (downloads only with --hydrate).
    eviction.require_local([f for f, _ in files], root=data_root, download_flag="--hydrate")

    backup_id = clock().astimezone(UTC).strftime("%Y%m%dT%H%M%SZ")
    manifest_path = backup_root / MANIFESTS_DIRNAME / f"backup={backup_id}.json"
    if manifest_path.exists():
        raise BackupRefused(f"a backup with id {backup_id} already exists; wait a second and rerun")

    plan: list[tuple[Path, str, str, str, int]] = []  # src, rel, target rel, action, size
    conflicts: list[dict[str, Any]] = []
    to_copy = 0
    for src, rel in files:
        size = src.stat().st_size
        target = backup_root / rel
        if not target.exists():
            plan.append((src, rel, rel, "copied", size))
            to_copy += size
            continue
        src_sha = sha256_file(src)
        # The current version may be the base copy or one stored beside it by an earlier run.
        versions = [target, *sorted(v for v in target.parent.glob(f"{target.name}.backup-*")
                                    if not v.name.endswith(".partial"))]
        same = next((v for v in versions if sha256_file(v) == src_sha), None)
        if same is not None:
            plan.append((src, rel, same.relative_to(backup_root).as_posix(), "identical", size))
        elif Path(rel).name in VERSIONED_NAMES:
            plan.append((src, rel, f"{rel}.backup-{backup_id}", "versioned", size))
            to_copy += size
        else:
            conflicts.append({"source": rel, "reason": "differs from the copy already in the backup; not copied"})
    free = free_bytes(dest)
    if to_copy * SPACE_MARGIN > free:
        raise BackupRefused(f"the destination has {free} bytes free; this backup needs {to_copy} plus 10%")

    entries = []
    for src, rel, target_rel, action, size in plan:
        target = backup_root / target_rel
        digest = sha256_file(target) if action == "identical" else _copy_once(src, target)
        entries.append({"source": rel, "path": target_rel, "sha256": digest, "bytes": size, "action": action})
    counts = {a: sum(e["action"] == a for e in entries) for a in ("copied", "identical", "versioned")}
    manifest = {
        "kind": "quantembrace-fmp-backup", "schema_version": 1, "backup_id": backup_id,
        "created_utc": clock().astimezone(UTC).isoformat(timespec="seconds"),
        "include_trials": include_trials, "counts": {**counts, "conflicts": len(conflicts)},
        "bytes_copied": sum(e["bytes"] for e in entries if e["action"] != "identical"),
        "files": entries, "conflicts": conflicts, "skipped": skipped,
    }
    data = (json.dumps(manifest, indent=2, sort_keys=True) + "\n").encode()
    _atomic_new(manifest_path, data)
    _atomic_new(manifest_path.with_name(manifest_path.name + ".sha256"),
                f"{hashlib.sha256(data).hexdigest()}  {manifest_path.name}\n".encode())
    return {**manifest, "manifest_path": str(manifest_path), "backup_root": str(backup_root)}


def verify(dest: Path, *, backup_id: str | None = None) -> dict[str, Any]:
    """Re-hash every file the manifests name. Reads the destination only."""
    backup_root = Path(dest).expanduser().resolve() / BACKUP_DIRNAME
    mdir = backup_root / MANIFESTS_DIRNAME
    manifests = sorted(mdir.glob("backup=*.json")) if mdir.is_dir() else []
    if backup_id:
        manifests = [m for m in manifests if m.name == f"backup={backup_id}.json"]
    if not manifests:
        raise BackupRefused(f"no backup manifest under {mdir}" + (f" with id {backup_id}" if backup_id else ""))
    problems: list[str] = []
    named: set[str] = set()
    checked = 0
    for manifest_path in manifests:
        data = manifest_path.read_bytes()
        side = manifest_path.with_name(manifest_path.name + ".sha256")
        expected = side.read_text(encoding="utf-8").split()[0] if side.is_file() else None
        if expected != hashlib.sha256(data).hexdigest():
            problems.append(f"{manifest_path.name}: the manifest does not match its .sha256 file")
            continue
        for entry in json.loads(data)["files"]:
            named.add(entry["path"])
            checked += 1
            target = backup_root / entry["path"]
            if not target.is_file():
                problems.append(f"missing: {entry['path']} ({manifest_path.name})")
            elif sha256_file(target) != entry["sha256"]:
                problems.append(f"changed: {entry['path']} ({manifest_path.name})")
    stray = sorted(
        p.relative_to(backup_root).as_posix() for p in backup_root.rglob("*")
        if p.is_file() and not p.relative_to(backup_root).as_posix().startswith(f"{MANIFESTS_DIRNAME}/")
        and p.relative_to(backup_root).as_posix() not in named
    ) if not backup_id else []
    return {"backup_root": str(backup_root), "manifests": [m.name for m in manifests], "files_checked": checked,
            "problems": problems, "unlisted": stray}


def _print_backup(result: dict[str, Any]) -> int:
    counts = result["counts"]
    print(f"Backup         {result['backup_id']}  ->  {result['backup_root']}")
    print(f"Files          {counts['copied']} copied, {counts['versioned']} stored as a new version, "
          f"{counts['identical']} already there (identical), {counts['conflicts']} conflict(s)")
    print(f"Bytes copied   {result['bytes_copied']}")
    print(f"Manifest       {result['manifest_path']}")
    for item in result["skipped"][:20]:
        print(f"  skipped      {item}")
    for conflict in result["conflicts"][:50]:
        print(f"  CONFLICT     {conflict['source']}: {conflict['reason']}")
    if result["conflicts"]:
        print("A stored response never changes, so one side is damaged. Nothing was overwritten. Compare the two "
              "files and the ingest's _manifest.jsonl before doing anything else.")
        return 2
    print("Next: python3 scripts/backtest/fmp_backup.py verify --dest <the same DIR>")
    return 0


def main(argv: list[str] | None = None, **overrides: Any) -> int:
    """``overrides`` (tests only): repo_root, data_root, synced, clock, free_bytes."""
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    sub = ap.add_subparsers(dest="command", required=True)
    p = sub.add_parser("backup", help="copy raw FMP data and the governance files to DIR (write-once)")
    p.add_argument("--dest", required=True, metavar="DIR", help="an existing directory outside the repo and iCloud")
    p.add_argument("--include-trials", action="store_true", help="also back up quarantine/fmp-trials/")
    p.add_argument("--hydrate", action="store_true",
                   help="download iCloud-evicted source files first, instead of stopping with the list")
    p = sub.add_parser("verify", help="re-hash the backup against its manifests")
    p.add_argument("--dest", required=True, metavar="DIR")
    p.add_argument("--backup", metavar="ID", help="verify one backup only (default: all of them)")
    args = ap.parse_args(argv)
    eviction.allow_downloads(getattr(args, "hydrate", False))
    try:
        if args.command == "backup":
            return _print_backup(backup(Path(args.dest), include_trials=args.include_trials, **overrides))
        result = verify(Path(args.dest), backup_id=args.backup)
        print(f"Backup root    {result['backup_root']}")
        print(f"Manifests      {len(result['manifests'])}; {result['files_checked']} file entries checked")
        for problem in result["problems"][:50]:
            print(f"  PROBLEM      {problem}")
        for item in result["unlisted"][:20]:
            print(f"  unlisted     {item} (no manifest names it)")
        print(f"Verdict        {'FAIL' if result['problems'] else 'OK'}")
        return 2 if result["problems"] else 0
    except ProviderError as exc:  # BackupRefused, EvictedFilesError
        print(f"REFUSED: {exc}")
        return 1
    finally:
        eviction.allow_downloads(False)


if __name__ == "__main__":
    sys.exit(main())
