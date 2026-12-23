"""Read one curated build ONLY through a pinned ``qe`` data snapshot (story E16-S1).

A provider build (``<lake>/<table>/build=<id>/`` with ``_build.json``) is written by
``promote`` and pinned by ``qe.data.snapshot.create_snapshot``. ``qe`` never reads a build
by directory: it is given a snapshot id, and

    1. loads the manifest ``<lake_root>/_snapshots/<id>.json`` and recomputes the id from its file
       entries exactly as ``create_snapshot`` does; an id that differs from the one asked for is
       refused. The id is a content hash of the (path, size, sha256) list, so a "consistent" edit
       (change a pinned file, rewrite its size and hash in the manifest, adjust the scope) yields
       another id and cannot pass as the pinned snapshot
    2. checks that the manifest pins exactly ONE build: every file lies under one
       ``build=<id>/`` directory, ``_build.json`` is among them, the scope names the same
       build id, and ``_build.json`` lists exactly the other pinned files with the same hashes
    3. re-hashes every pinned file (``verify_snapshot``) unless the caller already did; any
       missing or modified file fails closed
    4. on every later read, hashes the bytes it is about to parse and compares them with the
       manifest, so a file changed after step 3 is still refused

Files that macOS has evicted to iCloud (``dataless``) are refused with a list before anything is
hashed: reading them would stall on a download.

This module reads files; it writes nothing. Standard library at import; pyarrow is imported
when a Parquet file is read.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
from typing import Any

from qe.data.snapshot import SnapshotError, load_manifest, verify_snapshot

BUILD_META = "_build.json"
_SF_DATALESS = 0x40000000  # macOS st_flags bit for a file whose bytes live only in iCloud
_SNAPSHOT_ID_RE = re.compile(r"^ds-[0-9a-f]{16}$")


class PinnedBuildError(SnapshotError):
    """A snapshot does not pin one intact build, or a pinned file no longer matches it."""


@dataclass(frozen=True)
class PinnedFile:
    rel: str  # path inside the build directory, e.g. "part-0.parquet"
    lake_rel: str  # path relative to the lake root, as the manifest lists it
    size: int
    sha256: str


@dataclass(frozen=True)
class PinnedBuild:
    """One verified build, known only through its snapshot."""

    lake_root: Path
    snapshot_id: str
    scope: Mapping[str, Any]
    meta: Mapping[str, Any]  # the build's own _build.json, read from verified bytes
    build_id: str
    build_rel: str  # "<table>/build=<id>" relative to the lake root
    files: Mapping[str, PinnedFile]  # rel inside the build -> pinned file (data files only)

    def read_bytes(self, rel: str) -> bytes:
        """The bytes of one pinned data file, refused unless they hash to the manifest's value."""
        pinned = self.files.get(rel)
        if pinned is None:
            raise PinnedBuildError(f"{self.snapshot_id}: {rel!r} is not a file of the pinned build {self.build_id}")
        return _read_checked(self.lake_root, pinned.lake_rel, pinned.size, pinned.sha256, self.snapshot_id)

    def read_parquet(self, rel: str) -> Any:
        """One pinned Parquet file as a pyarrow Table, parsed from the checked bytes."""
        import pyarrow as pa
        import pyarrow.parquet as pq

        return pq.read_table(pa.BufferReader(self.read_bytes(rel)), partitioning=None)


def _read_checked(lake_root: Path, lake_rel: str, size: int, sha256: str, snapshot_id: str) -> bytes:
    path = Path(lake_root) / lake_rel
    try:
        data = path.read_bytes()
    except OSError as exc:
        raise PinnedBuildError(f"{snapshot_id}: cannot read pinned file {lake_rel} ({exc})") from None
    if len(data) != size or hashlib.sha256(data).hexdigest() != sha256:
        raise PinnedBuildError(f"{snapshot_id}: {lake_rel} no longer matches the snapshot (modified)")
    return data


def snapshot_id_for(entries: Iterable[Mapping[str, Any]]) -> str:
    """The snapshot id of these manifest file entries, computed exactly as
    ``qe.data.snapshot.create_snapshot`` computes it (entries in manifest order)."""
    ident = hashlib.sha256(
        "\n".join(f"{e['path']}:{e['size']}:{e['sha256']}" for e in entries).encode()
    ).hexdigest()
    return f"ds-{ident[:16]}"


def _check_entries(snapshot_id: str, entries: Any) -> list[dict[str, Any]]:
    """Well-formed file entries whose content hash is ``snapshot_id``, or PinnedBuildError."""
    if not isinstance(entries, list) or not entries:
        raise PinnedBuildError(f"{snapshot_id}: pins no files")
    for e in entries:
        if (not isinstance(e, dict) or not isinstance(e.get("path"), str) or type(e.get("size")) is not int
                or not isinstance(e.get("sha256"), str)):
            raise PinnedBuildError(f"{snapshot_id}: a manifest file entry is malformed ({e!r:.120})")
    paths = [e["path"] for e in entries]
    if len(set(paths)) != len(paths):
        raise PinnedBuildError(f"{snapshot_id}: the manifest lists a file twice")
    recomputed = snapshot_id_for(entries)
    if recomputed != snapshot_id:
        raise PinnedBuildError(f"{snapshot_id}: the manifest's file entries hash to {recomputed}, not {snapshot_id}; "
                               "the manifest was edited after the snapshot was taken. Refused")
    return entries


def evicted(paths: Iterable[Path]) -> list[Path]:
    """The paths that exist but are iCloud placeholders (no local bytes)."""
    out = []
    for path in paths:
        try:
            flags = getattr(os.stat(path), "st_flags", 0)
        except OSError:
            continue
        if flags & _SF_DATALESS:
            out.append(path)
    return out


def open_pinned_build(lake_root: str | Path, snapshot_id: str, *, verify: bool = True) -> PinnedBuild:
    """Load and check a snapshot that pins one build. Fails closed on any mismatch.

    ``verify=False`` skips the full re-hash of step 3 (each read still checks its own bytes);
    it exists for callers that verify the same snapshot themselves and is not the default.
    """
    lake_root = Path(lake_root)
    if not snapshot_id:
        raise PinnedBuildError("no snapshot id given; a pinned loader never reads an unpinned build")
    if not _SNAPSHOT_ID_RE.match(snapshot_id):
        raise PinnedBuildError(f"{snapshot_id!r} is not a snapshot id (ds-<16 hex>)")
    try:
        manifest = load_manifest(lake_root, snapshot_id)
    except SnapshotError as exc:
        raise PinnedBuildError(str(exc)) from None
    except (OSError, ValueError) as exc:
        raise PinnedBuildError(f"{snapshot_id}: unreadable manifest ({exc})") from None
    if not isinstance(manifest, dict):
        raise PinnedBuildError(f"{snapshot_id}: the manifest is not a JSON object")
    if manifest.get("snapshot_id") != snapshot_id:
        raise PinnedBuildError(f"{snapshot_id}: the manifest names {manifest.get('snapshot_id')!r}")
    scope = manifest.get("scope") or {}
    entries = _check_entries(snapshot_id, manifest.get("files"))

    by_path = {e["path"]: e for e in entries}
    metas = [p for p in by_path if PurePosixPath(p).name == BUILD_META]
    if len(metas) != 1:
        raise PinnedBuildError(f"{snapshot_id}: pins {len(metas)} {BUILD_META} files; a build snapshot pins exactly one")
    build_rel = str(PurePosixPath(metas[0]).parent)
    if not PurePosixPath(build_rel).name.startswith("build="):
        raise PinnedBuildError(f"{snapshot_id}: {metas[0]} is not inside a build=<id> directory")
    outside = sorted(p for p in by_path if not p.startswith(build_rel + "/"))
    if outside:
        raise PinnedBuildError(f"{snapshot_id}: pins files outside {build_rel}: {outside[:3]}")
    build_id = PurePosixPath(build_rel).name.removeprefix("build=")
    if str(scope.get("build_id", "")) != build_id:
        raise PinnedBuildError(f"{snapshot_id}: scope names build {scope.get('build_id')!r}, the files are of {build_id}")

    gone = evicted(lake_root / p for p in by_path)
    if gone:
        listed = ", ".join(str(p) for p in gone[:10])
        raise PinnedBuildError(f"{snapshot_id}: {len(gone)} pinned file(s) are evicted to iCloud and were not read: "
                               f"{listed}. Download them (brctl download <file>, per file) and run again.")
    if verify:
        problems = verify_snapshot(lake_root, manifest)
        if problems:
            raise PinnedBuildError(f"{snapshot_id}: the lake no longer matches the snapshot: {'; '.join(problems[:3])}")

    meta_entry = by_path[metas[0]]
    raw = _read_checked(lake_root, metas[0], meta_entry["size"], meta_entry["sha256"], snapshot_id)
    try:
        meta = json.loads(raw.decode("utf-8"))
        listed = {f["path"]: f for f in meta["files"]}
    except (ValueError, KeyError, TypeError):
        raise PinnedBuildError(f"{snapshot_id}: {metas[0]} is not a readable build record") from None
    if str(meta.get("build_id", build_id)) != build_id:
        raise PinnedBuildError(f"{snapshot_id}: {BUILD_META} names build {meta.get('build_id')!r}, not {build_id}")

    files: dict[str, PinnedFile] = {}
    for lake_rel, entry in by_path.items():
        if lake_rel == metas[0]:
            continue
        rel = lake_rel[len(build_rel) + 1:]
        record = listed.get(rel)
        if record is None:
            raise PinnedBuildError(f"{snapshot_id}: pins {rel}, which the build record does not list")
        if (record.get("sha256"), record.get("size")) != (entry["sha256"], entry["size"]):
            raise PinnedBuildError(f"{snapshot_id}: {rel} differs between the snapshot and the build record")
        files[rel] = PinnedFile(rel, lake_rel, int(entry["size"]), str(entry["sha256"]))
    unpinned = sorted(set(listed) - set(files))
    if unpinned:
        raise PinnedBuildError(f"{snapshot_id}: the build lists {len(unpinned)} file(s) the snapshot does not pin "
                               f"({unpinned[:3]}); snapshot the whole build")
    return PinnedBuild(lake_root, snapshot_id, dict(scope), meta, build_id, build_rel, files)


def check_columns(table: Any, expected: tuple[str, ...], allowed_versions: Iterable[str], where: str) -> None:
    """A pinned Parquet file must carry a known schema_version and exactly the declared columns."""
    version = (table.schema.metadata or {}).get(b"schema_version", b"").decode()
    allowed = tuple(allowed_versions)
    if version not in allowed:
        raise PinnedBuildError(f"{where}: schema_version {version or 'missing'!r}, this code reads {list(allowed)}")
    names = tuple(table.column_names)
    if names != expected:
        unknown, missing = sorted(set(names) - set(expected)), sorted(set(expected) - set(names))
        detail = f"unknown {unknown}, missing {missing}" if unknown or missing else "same names, different order"
        raise PinnedBuildError(f"{where}: columns differ from the declared schema ({detail})")
