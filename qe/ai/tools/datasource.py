"""Pinned research data source: verify a corrected price artifact, read-only.

A research config may pin its price data to one artifact
(``ResearchRunConfig.data_source``): a dataset directory, the snapshot id it
must verify against, and the session-calendar version it was built with. This
module refuses — it never repairs and never falls back — when:

  * the calendar is missing, edited (digest mismatch) or unreadable;
  * the dataset directory is missing or is not the named dataset;
  * the expected snapshot manifest is missing or names a different id;
  * any file in the snapshot is missing or has changed (full re-hash);
  * the snapshot was built with a different calendar version/digest.

Nothing is written: no snapshot is created in the artifact, and the book's own
lake (``backtest-data/lake``) is never consulted as a substitute.
"""

from pathlib import Path

from qe.ai.config import DataSourceConfig
from qe.ai.tools.corporate_actions import (
    CorporateActionLedger,
    LedgerError,
    ledger_path,
    read_ledger,
)
from qe.data.session_calendar import CalendarError, SessionCalendar, load_calendar
from qe.data.snapshot import SnapshotError, load_manifest, verify_snapshot

NO_FALLBACK = "No fallback to the original lake was attempted."


class DataSourceRefused(RuntimeError):
    """The pinned data source could not be verified; carries what was asked for and found."""

    def __init__(self, requested: str, expected_snapshot: str, actual: str, reason: str):
        self.requested, self.expected_snapshot, self.actual, self.reason = (
            requested, expected_snapshot, actual, reason,
        )  # fmt: skip
        super().__init__(
            "\n".join(
                (
                    "pinned research data source refused",
                    f"requested_dataset={requested}",
                    f"expected_snapshot={expected_snapshot}",
                    f"actual={actual}",
                    f"reason: {reason}",
                    NO_FALLBACK,
                )
            )
        )


def load_calendar_or_refuse(version: str, base_dir: str | Path) -> SessionCalendar:
    """Load a calendar version; a missing file or a failed digest check is a refusal."""
    try:
        return load_calendar(version, base_dir)
    except CalendarError as exc:  # missing, or digest/schema/entry validation failed
        raise DataSourceRefused(
            "calendar:" + version, "n/a", "unavailable", f"session calendar unusable: {exc}"
        ) from exc


def verify_pinned_source(
    src: DataSourceConfig, base_dir: str | Path, calendar: SessionCalendar
) -> Path:
    """Return the verified lake root for ``src`` or raise DataSourceRefused. Read-only."""
    lake_root = Path(base_dir) / src.lake_root

    def refuse(actual: str, reason: str) -> DataSourceRefused:
        return DataSourceRefused(src.dataset, src.snapshot_id, actual, reason)

    if lake_root.name != src.dataset:
        raise refuse(lake_root.name, f"lake_root does not name the dataset {src.dataset!r}")
    if not lake_root.is_dir():
        raise refuse("missing", f"dataset directory {lake_root} does not exist")
    try:
        manifest = load_manifest(lake_root, src.snapshot_id)
    except SnapshotError as exc:
        found = sorted(p.stem for p in (lake_root / "_snapshots").glob("ds-*.json"))
        raise refuse(f"snapshots on disk: {found or 'none'}", str(exc)) from exc
    if manifest.get("snapshot_id") != src.snapshot_id:
        raise refuse(str(manifest.get("snapshot_id")), "manifest names a different snapshot id")
    scope = manifest.get("scope", {})
    if scope.get("calendar_version") != calendar.version or scope.get("calendar_digest") != (
        calendar.digest
    ):
        raise refuse(
            f"snapshot built with calendar {scope.get('calendar_version')} "
            f"({str(scope.get('calendar_digest'))[:16]}…)",
            f"calendar mismatch: config {calendar.version} ({calendar.digest[:16]}…)",
        )
    problems = verify_snapshot(lake_root, manifest)
    if problems:
        raise refuse(
            f"{len(problems)} of {manifest['n_files']} files do not verify",
            "snapshot verification failed: " + "; ".join(problems[:3]),
        )
    return lake_root


def load_ledger_or_refuse(
    version: str, base_dir: str | Path, expected_snapshot: str
) -> CorporateActionLedger:
    """The pinned corporate-action ledger: it must exist, pass its digest check and have been
    detected on exactly the pinned snapshot. Anything else is a refusal, never a skip."""
    path = ledger_path(version, base_dir)

    def refuse(actual: str, reason: str) -> DataSourceRefused:
        return DataSourceRefused(f"corporate_actions:{version}", expected_snapshot, actual, reason)

    if not path.exists():
        raise refuse("missing", f"no corporate-action ledger at {path}")
    try:
        ledger = read_ledger(path)
    except (LedgerError, ValueError, KeyError) as exc:
        raise refuse("unreadable", f"ledger unusable: {exc}") from exc
    if ledger.source_snapshot_id != expected_snapshot:
        raise refuse(
            f"ledger detected on {ledger.source_snapshot_id}",
            "the ledger was not detected on the pinned snapshot",
        )
    return ledger
