"""Promote a validated, human-approved ingest into the lake; snapshot the result (story E09-S5).

``promote`` is the only path from a provider's quarantine area into a lake root. It
refuses unless ALL of these hold, and it checks them before writing anything:

    1. the dataset's registry entry is PROMOTED or RESEARCH_ONLY, signed by a person,
       and names this ingest's gate report by path and SHA-256 (``registry.py``)
    2. that report's verdict is PASS
    3. the ingest on disk is still the one the report describes (same content fingerprint,
       every response file still matching its hash)
    4. a curator exists for the dataset and every row it produces fits its declared schema

What it writes: one NEW directory ``<lake>/<table>/build=<id>/`` holding the curated
Parquet files and ``_build.json``. The id is derived from the raw content and the curator
version, so promoting the same ingest again finds the build and writes nothing. An
existing build directory is never modified, replaced or deleted; neither is any other
lake file or any raw file. The build is written to a temporary sibling directory and
renamed into place, so a crash leaves no half-written build.

``snapshot_build`` pins a build with the lake's existing mechanism
(``qe.data.snapshot.create_snapshot``).

Parquet needs ``pyarrow`` and the snapshot function lives in ``qe``; both are imported
only inside the functions that use them, so the rest of the provider package stays
standard-library-only.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
import dataclasses
from dataclasses import dataclass
from datetime import UTC, date, datetime
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import shutil
from typing import Any

from backtesting.eviction import require_local
from backtesting.providers.base import ProviderConfigError
from backtesting.providers.catalog import DatasetSpec
from backtesting.providers.registry import (
    REHEARSAL_APPROVER,
    PromotionRefused,
    RegistryEntry,
    load_registry,
    require_approval,
    require_promotable,
)
from backtesting.providers.validate import (
    PASS,
    REPORT_JSON,
    IngestCorrupt,
    IngestView,
    LandedResponse,
    load_report,
)

BUILD_META = "_build.json"
COLUMN_TYPES = ("string", "int64", "float64", "bool", "date", "timestamp")


@dataclass(frozen=True)
class Column:
    name: str
    type: str  # one of COLUMN_TYPES; "timestamp" is timezone-aware, stored as UTC
    nullable: bool = True


# Every curated table carries these (docs/fmp/08 §1). ``raw_ref`` and ``retrieved_at`` come
# from the curator (only it knows which response a row came from); the rest are stamped here.
PROVENANCE_COLUMNS = (
    Column("provider", "string", nullable=False),
    Column("provider_dataset", "string", nullable=False),
    Column("raw_ref", "string", nullable=False),
    Column("retrieved_at", "timestamp", nullable=False),
    Column("schema_version", "int64", nullable=False),
)

CurateFn = Callable[[Iterable[LandedResponse]], Mapping[str, Sequence[Mapping[str, Any]]]]


@dataclass(frozen=True)
class Curator:
    """Maps one provider dataset to one curated table.

    ``curate`` receives the verified responses and returns ``{relative file path: rows}``.
    Each row must set ``raw_ref`` and ``retrieved_at`` from the response it came from.
    Bump ``version`` whenever the mapping changes: it is part of the build id.
    """

    dataset: str
    lake: str  # lake root under the data root, e.g. "lake" or "lake_v2/us-fmp-v1"
    table: str  # table path under the lake root, e.g. "reference/corporate_actions"
    schema_version: int
    version: str
    columns: tuple[Column, ...]
    curate: CurateFn
    streaming: bool = False  # check and write one file at a time (large tables); see _write_streaming

    def all_columns(self) -> tuple[Column, ...]:
        return (*self.columns, *PROVENANCE_COLUMNS)

    def check(self) -> None:
        reserved = {c.name for c in PROVENANCE_COLUMNS}
        names = [c.name for c in self.columns]
        if not names or len(set(names)) != len(names) or reserved & set(names):
            raise ProviderConfigError(f"curator {self.dataset!r}: column names must be unique, non-empty and "
                                      f"must not include the provenance columns {sorted(reserved)}")
        bad = sorted(c.name for c in self.columns if c.type not in COLUMN_TYPES)
        if bad:
            raise ProviderConfigError(f"curator {self.dataset!r}: columns {bad} have a type outside {COLUMN_TYPES}")
        for part in (self.lake, self.table):
            path = PurePosixPath(part)
            if not part or path.is_absolute() or ".." in path.parts:
                raise ProviderConfigError(f"curator {self.dataset!r}: {part!r} must be a relative path without '..'")
        if not isinstance(self.schema_version, int) or self.schema_version < 1 or not self.version:
            raise ProviderConfigError(f"curator {self.dataset!r}: schema_version (>= 1) and version are required")


# ── rows ──────────────────────────────────────────────────────────────────────
def _fits(value: Any, kind: str) -> bool:
    if kind == "string":
        return isinstance(value, str)
    if kind == "bool":
        return isinstance(value, bool)
    if kind == "int64":
        return isinstance(value, int) and not isinstance(value, bool)
    if kind == "float64":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if kind == "date":
        return isinstance(value, date) and not isinstance(value, datetime)
    if kind == "timestamp":
        return isinstance(value, datetime) and value.tzinfo is not None
    return False


def check_row(columns: Mapping[str, Column], row: Mapping[str, Any], where: str) -> None:
    """Refuse a row that does not fit a declared schema: unknown column, empty required value, wrong type."""
    unknown = sorted(set(row) - set(columns))
    if unknown:
        raise PromotionRefused(f"{where}: columns {unknown} are not in the declared schema")
    for name, column in columns.items():
        value = row.get(name)
        if value is None:
            if not column.nullable:
                raise PromotionRefused(f"{where}: {name} is required and is empty")
        elif not _fits(value, column.type):
            raise PromotionRefused(f"{where}: {name}={value!r} is not a {column.type}")


def _produce(curator: Curator, view: IngestView) -> Mapping[str, Sequence[Mapping[str, Any]]]:
    """Run the curator and check every file path it names. Rows are not built or checked here."""
    curator.check()
    try:
        produced = curator.curate(view.responses())
    except IngestCorrupt as exc:
        raise PromotionRefused(f"the ingest is damaged: {exc}. Nothing was written.") from exc
    for rel in produced:
        path = PurePosixPath(rel)
        if (path.is_absolute() or ".." in path.parts or path.suffix != ".parquet"
                or any(p.startswith(("_", ".")) for p in path.parts)):
            raise PromotionRefused(f"curator {curator.dataset!r} returned an unusable file path {rel!r}")
    return produced


def _check_file(curator: Curator, view: IngestView, rel: str, rows: Sequence[Mapping[str, Any]], *,
                provider: str) -> list[dict[str, Any]]:
    """Check one file's rows against the declared schema and the ingest. Writes nothing."""
    columns = {c.name: c for c in curator.all_columns()}
    valid_refs = {f"{view.ingest_ref}#{e.request_hash}" for e in view.entries}
    stamped = {"provider": provider, "provider_dataset": curator.dataset, "schema_version": curator.schema_version}
    checked = []
    for number, row in enumerate(rows):
        full = {**stamped, **row}
        where = f"{rel} row {number}"
        check_row(columns, full, where)
        if any(full[k] != v for k, v in stamped.items()):
            raise PromotionRefused(f"{where}: provider, provider_dataset and schema_version are set by promote")
        if full["raw_ref"] not in valid_refs:
            raise PromotionRefused(f"{where}: raw_ref {full['raw_ref']!r} is not a response in this ingest")
        checked.append({name: full.get(name) for name in columns})
    return checked


def curation_report(curator: Curator, produced: Any) -> dict[str, Any] | None:
    """What the curator kept, dropped and why, as JSON-ready data, if it says: a ``report`` on the mapping it
    returned, or a ``last_report`` on its curate callable (an object with ``as_dict``, a dataclass or a dict).
    Stored in the build record so the person who approves sees the drops, not only the rows kept."""
    rep = getattr(produced, "report", None)
    if rep is None:
        rep = getattr(curator.curate, "last_report", None)
    if rep is None:
        return None
    if hasattr(rep, "as_dict"):
        rep = rep.as_dict()
    elif dataclasses.is_dataclass(rep) and not isinstance(rep, type):
        rep = dataclasses.asdict(rep)
    return json.loads(json.dumps(rep, default=str, sort_keys=True))


def _curate_rows(curator: Curator, view: IngestView, *, provider: str,
                 sink: dict[str, Any] | None = None) -> dict[str, list[dict[str, Any]]]:
    """Run the curator and check every row against the declared schema. Writes nothing.
    ``sink["curation"]`` receives the curator's own report, if it gives one."""
    produced = _produce(curator, view)
    out: dict[str, list[dict[str, Any]]] = {}
    for rel in sorted(produced):
        checked = _check_file(curator, view, rel, produced[rel], provider=provider)
        if checked:
            out[rel] = checked
    if sink is not None:
        sink["curation"] = curation_report(curator, produced)
    if not out:
        raise PromotionRefused(f"curator {curator.dataset!r} produced no rows; there is nothing to promote")
    return out


def _write_streaming(curator: Curator, view: IngestView, out_dir: Path, *, provider: str,
                     build_id: str, sink: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """Check and write one file at a time, so only one file's rows are ever held as dicts.

    Used for curators whose output is too large to hold at once (US daily prices). A refusal
    part-way raises; the caller writes into a temporary directory that is then removed, so a
    refused promotion still leaves nothing behind.
    """
    produced = _produce(curator, view)
    files: list[dict[str, Any]] = []
    for rel in sorted(produced):
        checked = _check_file(curator, view, rel, produced[rel], provider=provider)
        if checked:
            files += _write_tables(curator, {rel: checked}, out_dir, build_id=build_id)
    if sink is not None:  # after every file was built: a lazy curator's counts are complete only now
        sink["curation"] = curation_report(curator, produced)
    if not files:
        raise PromotionRefused(f"curator {curator.dataset!r} produced no rows; there is nothing to promote")
    return files


def _require_pyarrow() -> Any:
    try:
        import pyarrow
        import pyarrow.parquet
    except ImportError:
        raise PromotionRefused(
            "writing Parquet needs pyarrow, which this interpreter does not have. "
            "Run promote with the research interpreter (the one that runs qe). Nothing was written.") from None
    return pyarrow


def write_parquet_files(columns: Sequence[Column], rows_by_file: Mapping[str, Sequence[Mapping[str, Any]]],
                        out_dir: Path, *, metadata: Mapping[str, str]) -> list[dict[str, Any]]:
    """Write ``{relative path: rows}`` as Parquet under ``out_dir`` with an explicit schema.

    Returns one record per file (path, rows, size, sha256) — what ``_build.json`` lists.
    """
    pa = _require_pyarrow()
    import pyarrow.parquet as pq

    types = {"string": pa.string(), "int64": pa.int64(), "float64": pa.float64(), "bool": pa.bool_(),
             "date": pa.date32(), "timestamp": pa.timestamp("us", tz="UTC")}
    schema = pa.schema([pa.field(c.name, types[c.type], nullable=c.nullable) for c in columns],
                       metadata=dict(metadata))
    files = []
    for rel, rows in rows_by_file.items():
        arrays = []
        for column in columns:
            values = [row[column.name] for row in rows]
            if column.type == "timestamp":
                values = [v.astimezone(UTC) if v is not None else None for v in values]
            arrays.append(pa.array(values, type=types[column.type]))
        target = out_dir / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        pq.write_table(pa.Table.from_arrays(arrays, schema=schema), target)
        files.append({"path": rel, "rows": len(rows), "size": target.stat().st_size, "sha256": _sha256(target)})
    return files


def _write_tables(curator: Curator, rows_by_file: Mapping[str, list[dict[str, Any]]], out_dir: Path, *,
                  build_id: str) -> list[dict[str, Any]]:
    """Write a curator's Parquet files under ``out_dir`` (which must already exist and be ours)."""
    return write_parquet_files(
        curator.all_columns(), rows_by_file, out_dir,
        metadata={"schema_version": str(curator.schema_version), "table": curator.table,
                  "provider_dataset": curator.dataset, "curator_version": curator.version, "build_id": build_id})


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


# ── builds ────────────────────────────────────────────────────────────────────
def build_id_for(curator: Curator, *, provider: str, content_fingerprint: str) -> str:
    ident = json.dumps({"provider": provider, "dataset": curator.dataset, "lake": curator.lake,
                        "table": curator.table, "schema_version": curator.schema_version,
                        "curator_version": curator.version, "content": content_fingerprint}, sort_keys=True)
    return hashlib.sha256(ident.encode()).hexdigest()[:16]


def table_dir(data_root: Path, curator: Curator) -> Path:
    return Path(data_root) / curator.lake / curator.table


def verify_build(build_dir: Path) -> list[str]:
    """Compare a build's files to its ``_build.json``. Empty list == intact."""
    build_dir = Path(build_dir)
    require_local([build_dir / BUILD_META], root=build_dir.parent, download_flag="--hydrate")
    try:
        meta = json.loads((build_dir / BUILD_META).read_text(encoding="utf-8"))
        listed = {f["path"]: f for f in meta["files"]}
    except (OSError, ValueError, KeyError, TypeError):
        return [f"{build_dir.name}: no readable {BUILD_META}"]
    require_local([build_dir / rel for rel in listed], root=build_dir.parent, download_flag="--hydrate")
    problems = []
    for rel, info in sorted(listed.items()):
        path = build_dir / rel
        if not path.is_file():
            problems.append(f"missing: {rel}")
        elif path.stat().st_size != info["size"] or _sha256(path) != info["sha256"]:
            problems.append(f"modified: {rel}")
    on_disk = {str(p.relative_to(build_dir)) for p in build_dir.rglob("*") if p.is_file()}
    problems += [f"unexpected: {rel}" for rel in sorted(on_disk - set(listed) - {BUILD_META})]
    return problems


def existing_build(final: Path) -> dict[str, Any] | None:
    """The record of a build that is already in place, or None. A directory at that path which
    does not match its own record is refused and left untouched."""
    final = Path(final)
    if not final.exists():
        return None
    problems = verify_build(final)
    if problems:
        raise PromotionRefused(f"{final} exists but does not match its own record ({'; '.join(problems[:3])}). "
                               "It was left untouched; investigate before building again.")
    return json.loads((final / BUILD_META).read_text(encoding="utf-8")) | {
        "build_dir": str(final), "already_existed": True}


def commit_build(root: Path, build_id: str, write: Callable[[Path], list[dict[str, Any]]],
                 meta_for: Callable[[list[dict[str, Any]]], dict[str, Any]]) -> dict[str, Any]:
    """Write a build into a temporary sibling of ``<root>/build=<id>`` and rename it into place.

    ``write`` puts the data files in the directory it is given and returns their records;
    ``meta_for`` turns those records into the ``_build.json`` content. Nothing that already
    exists is modified; a crash leaves no half-written build.
    """
    root, final = Path(root), Path(root) / f"build={build_id}"
    if final.exists():
        raise PromotionRefused(f"{final} already exists; it was left untouched")
    root.mkdir(parents=True, exist_ok=True)
    tmp = root / f".build={build_id}.tmp-{os.getpid()}"
    if tmp.exists():
        shutil.rmtree(tmp)  # ours: same build id, same process id, from an earlier failed attempt
    tmp.mkdir()
    try:
        meta = meta_for(write(tmp))
        (tmp / BUILD_META).write_text(json.dumps(meta, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        if final.exists():
            raise PromotionRefused(f"{final} appeared while this build was being written; it was left untouched")
        os.rename(tmp, final)
    except BaseException:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    return meta | {"build_dir": str(final), "already_existed": False}


def list_builds(data_root: Path, curator: Curator) -> list[dict[str, Any]]:
    """Every finished build of a curator's table, oldest first."""
    root = table_dir(data_root, curator)
    builds = []
    require_local([p / BUILD_META for p in sorted(root.glob("build=*"))] if root.is_dir() else [],
                  root=root, download_flag="--hydrate")
    for path in sorted(root.glob("build=*")) if root.is_dir() else []:
        try:
            builds.append(json.loads((path / BUILD_META).read_text(encoding="utf-8")) | {"build_dir": str(path)})
        except (OSError, ValueError):
            continue
    return sorted(builds, key=lambda b: (b.get("created_utc", ""), b.get("build_id", "")))


def write_curated(curator: Curator, view: IngestView, out_dir: Path, *, provider: str,
                  build_id: str = "unpromoted") -> list[dict[str, Any]]:
    """The curate step on its own: map the ingest and write Parquet into a NEW ``out_dir``.

    No gate is applied here — this is not promotion, and callers must not point it at a
    lake root (``FmpAdapter.curate`` refuses to).
    """
    out_dir = Path(out_dir)
    if out_dir.exists():
        raise PromotionRefused(f"{out_dir} already exists; curated output is only ever written to a new directory")
    if view.structural_errors():
        raise PromotionRefused("the ingest is damaged: " + "; ".join(f.message for f in view.structural_errors()))
    rows = _curate_rows(curator, view, provider=provider)
    _require_pyarrow()
    out_dir.mkdir(parents=True)
    try:
        return _write_tables(curator, rows, out_dir, build_id=build_id)
    except BaseException:
        shutil.rmtree(out_dir, ignore_errors=True)
        raise


def promote(*, provider: str, spec: DatasetSpec, ingest_dir: Path, ingest_ref: str, data_root: Path,
            registry_path: Path, curators: Mapping[str, Curator], known_datasets: Iterable[str],
            clock: Callable[[], datetime] = lambda: datetime.now(UTC),
            allow_rehearsal: bool = False) -> dict[str, Any]:
    """Gate, then build. Returns the build's metadata plus ``already_existed``.

    Raises ``PromotionRefused`` (or ``RegistryError``) with nothing written if any gate fails.
    """
    ingest_dir, data_root = Path(ingest_dir), Path(data_root)
    dataset = spec.name
    if not ingest_dir.is_dir():
        raise PromotionRefused(f"no ingest directory {ingest_dir}; nothing to promote")

    # 1. the human gate
    registry = load_registry(registry_path, known_datasets=set(known_datasets))
    require_promotable(registry, dataset)
    loaded = load_report(ingest_dir)
    report_ref = f"{ingest_ref.rstrip('/')}/{REPORT_JSON}"
    if loaded is None:
        raise PromotionRefused(f"no gate report in {ingest_dir}; run validate first, then have it approved")
    report, report_sha256 = loaded
    entry: RegistryEntry = require_approval(registry, dataset, report_ref=report_ref, report_sha256=report_sha256)
    if entry.approved_by == REHEARSAL_APPROVER and not allow_rehearsal:
        raise PromotionRefused(f"dataset {dataset!r} is 'approved' by a dress-rehearsal registry ({registry_path}); "
                               "that is not an approval. Nothing was written.")

    # 2. the report itself
    if report.get("dataset") != dataset or report.get("ingest") != ingest_ref.rstrip("/"):
        raise PromotionRefused("the gate report describes a different dataset or ingest")
    if report.get("verdict") != PASS:
        raise PromotionRefused(f"the gate report's verdict is {report.get('verdict')}; only a PASS can be promoted")

    # 3. the ingest is still what was validated
    view = IngestView(spec, ingest_dir, ingest_ref=ingest_ref)
    if view.structural_errors():
        raise PromotionRefused("the ingest is damaged since validation: "
                               + "; ".join(f.message for f in view.structural_errors()))
    fingerprint = view.fingerprint()
    if fingerprint != report.get("content_fingerprint"):
        raise PromotionRefused("the ingest changed after it was validated (responses were added or replaced). "
                               "Validate again and have the new report approved.")

    # 4. the mapping
    curator = curators.get(dataset)
    if curator is None:
        raise PromotionRefused(f"no curator is registered for dataset {dataset!r}: its mapping to the canonical "
                               "model has not been built yet. Nothing was written.")
    if curator.dataset != dataset:
        raise ProviderConfigError(f"curator registered under {dataset!r} is for {curator.dataset!r}")
    curator.check()
    build_id = build_id_for(curator, provider=provider, content_fingerprint=fingerprint)
    root = table_dir(data_root, curator)
    already = existing_build(root / f"build={build_id}")
    if already is not None:
        return already

    _require_pyarrow()
    sink: dict[str, Any] = {}
    if not curator.streaming:
        rows = _curate_rows(curator, view, provider=provider, sink=sink)  # also re-verifies every response hash

    # 5. write to a temporary sibling, then rename into place
    def meta_for(files: list[dict[str, Any]]) -> dict[str, Any]:
        return {
            "build_id": build_id,
            "provider": provider,
            "dataset": dataset,
            "lake": curator.lake,
            "table": curator.table,
            "schema_version": curator.schema_version,
            "curator_version": curator.version,
            "columns": [{"name": c.name, "type": c.type, "nullable": c.nullable} for c in curator.all_columns()],
            "source": {"ingest": ingest_ref.rstrip("/"), "content_fingerprint": fingerprint,
                       "responses": len(view.entries)},
            "gate": {"report": report_ref, "report_sha256": report_sha256, "verdict": report["verdict"],
                     "warnings": report.get("warnings", 0)},
            "approval": {"trust_state": entry.trust_state, "backtest_eligible": entry.backtest_eligible,
                         "eligibility_note": entry.eligibility_note, "approved_by": entry.approved_by,
                         "approved_on": entry.approved_on.isoformat() if entry.approved_on else None},
            "rows": sum(f["rows"] for f in files),
            "files": files,
            "curation": sink.get("curation"),
            "created_utc": clock().astimezone(UTC).isoformat(timespec="seconds"),
        }

    if curator.streaming:
        return commit_build(root, build_id, lambda tmp: _write_streaming(curator, view, tmp, provider=provider,
                                                                         build_id=build_id, sink=sink), meta_for)
    return commit_build(root, build_id, lambda tmp: _write_tables(curator, rows, tmp, build_id=build_id), meta_for)


def snapshot_build(*, data_root: Path, curator: Curator, build_id: str | None = None) -> dict[str, Any]:
    """Pin one build with the lake's snapshot mechanism. Returns the snapshot manifest."""
    builds = list_builds(data_root, curator)
    if not builds:
        raise PromotionRefused(f"no build of {curator.lake}/{curator.table} exists; promote first")
    if build_id is None:
        if len(builds) > 1:
            ids = ", ".join(b["build_id"] for b in builds)
            raise PromotionRefused(f"{len(builds)} builds exist ({ids}); say which one with --build")
        chosen = builds[0]
    else:
        match = [b for b in builds if b["build_id"] == build_id]
        if not match:
            raise PromotionRefused(f"no build {build_id!r} of {curator.lake}/{curator.table}")
        chosen = match[0]
    build_dir = Path(chosen["build_dir"])
    problems = verify_build(build_dir)
    if problems:
        raise PromotionRefused(f"build {chosen['build_id']} does not match its own record "
                               f"({'; '.join(problems[:3])}); it will not be snapshotted")
    try:
        from qe.data.snapshot import create_snapshot
    except ImportError as exc:
        raise PromotionRefused(
            f"cannot import qe.data.snapshot ({exc}). Run snapshot from the repository with the research "
            "interpreter (the one that runs qe).") from None
    lake_root = Path(data_root) / curator.lake
    files = [build_dir / f["path"] for f in chosen["files"]] + [build_dir / BUILD_META]
    scope = {
        "kind": "provider_build",
        "provider": chosen["provider"],
        "dataset": chosen["dataset"],
        "table": chosen["table"],
        "build_id": chosen["build_id"],
        "schema_version": chosen["schema_version"],
        "trust_state": chosen["approval"]["trust_state"],
        "backtest_eligible": chosen["approval"]["backtest_eligible"],
        "source_ingest": chosen["source"]["ingest"],
    }
    return create_snapshot(lake_root, files, scope)
