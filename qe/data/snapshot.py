"""Data snapshots: pin the exact lake bytes a run reads.

A snapshot manifest lists every file in the run's scope with its size and
SHA-256. The snapshot id is a content hash of that list, so identical scopes
yield identical ids (idempotent), and any post-hoc mutation of the lake is
detectable by re-verification. Manifests live in ``{lake_root}/_snapshots/``.
"""

from datetime import UTC, datetime
import hashlib
import json
from pathlib import Path
from typing import Any


class SnapshotError(RuntimeError):
    pass


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _manifest_dir(lake_root: Path) -> Path:
    return Path(lake_root) / "_snapshots"


def snapshot_id_for(entries: list[dict[str, Any]]) -> str:
    """The id of a manifest's file entries (in manifest order): ``ds-`` + 16 hex of
    SHA-256 over ``path:size:sha256`` lines. ``create_snapshot`` and ``load_manifest`` share it."""
    ident = hashlib.sha256(
        "\n".join(f"{e['path']}:{e['size']}:{e['sha256']}" for e in entries).encode()
    ).hexdigest()
    return f"ds-{ident[:16]}"


def create_snapshot(
    lake_root: str | Path, files: list[Path], scope: dict[str, Any]
) -> dict[str, Any]:
    """Hash ``files`` (paths relative to lake_root), write the manifest, and
    return it. Re-creating an identical snapshot is a no-op returning the same id."""
    lake_root = Path(lake_root)
    entries = []
    for f in sorted(files):
        rel = str(Path(f).resolve().relative_to(lake_root.resolve()))
        entries.append({"path": rel, "size": f.stat().st_size, "sha256": _sha256_file(f)})
    snapshot_id = snapshot_id_for(entries)
    manifest = {
        "snapshot_id": snapshot_id,
        "created_utc": datetime.now(UTC).isoformat(timespec="seconds"),
        "scope": scope,
        "n_files": len(entries),
        "files": entries,
    }
    out = _manifest_dir(lake_root) / f"{snapshot_id}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    if not out.exists():
        out.write_text(json.dumps(manifest, indent=2, sort_keys=True, default=str))
    return manifest


def load_manifest(lake_root: str | Path, snapshot_id: str) -> dict[str, Any]:
    """Read a manifest and check it IS ``snapshot_id``: its file entries must hash to that id.

    ``verify_snapshot`` re-hashes the files against the entries; this closes the other half — an
    edited manifest (entries rewritten to match edited files) no longer passes under the old id.
    """
    path = _manifest_dir(Path(lake_root)) / f"{snapshot_id}.json"
    if not path.exists():
        raise SnapshotError(f"unknown snapshot: {snapshot_id} (no {path})")
    try:
        manifest = json.loads(path.read_text())
        entries = manifest["files"]
        recomputed = snapshot_id_for(entries)
    except (ValueError, KeyError, TypeError) as exc:
        raise SnapshotError(f"snapshot {snapshot_id}: manifest {path} is malformed ({exc})") from None
    if recomputed != snapshot_id or manifest.get("snapshot_id") != snapshot_id:
        raise SnapshotError(f"snapshot {snapshot_id}: manifest {path} does not match its id (its files hash to "
                            f"{recomputed}); the manifest was edited — refusing to use it")
    return manifest


def verify_snapshot(lake_root: str | Path, manifest: dict[str, Any]) -> list[str]:
    """Re-hash every file in the manifest; return a list of mismatch
    descriptions (empty list == snapshot intact)."""
    lake_root = Path(lake_root)
    problems = []
    for entry in manifest["files"]:
        path = lake_root / entry["path"]
        if not path.exists():
            problems.append(f"missing: {entry['path']}")
        elif path.stat().st_size != entry["size"] or _sha256_file(path) != entry["sha256"]:
            problems.append(f"modified: {entry['path']}")
    return problems
