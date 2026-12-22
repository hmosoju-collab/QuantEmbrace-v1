"""``load_manifest`` refuses a manifest whose entries no longer hash to its id (2026-12-22 review)."""

from __future__ import annotations

import json

import pytest

from qe.data.snapshot import (
    SnapshotError,
    create_snapshot,
    load_manifest,
    snapshot_id_for,
    verify_snapshot,
)


def _snap(tmp_path):
    lake = tmp_path / "lake"
    (lake / "ohlcv").mkdir(parents=True)
    f = lake / "ohlcv" / "a.parquet"
    f.write_bytes(b"original")
    return lake, f, create_snapshot(lake, [f], {"kind": "test"})


def test_a_created_snapshot_loads_and_its_id_is_the_shared_hash(tmp_path):
    lake, _, man = _snap(tmp_path)
    assert load_manifest(lake, man["snapshot_id"]) == man
    assert snapshot_id_for(man["files"]) == man["snapshot_id"]


def test_a_consistently_edited_manifest_is_refused(tmp_path):
    lake, f, man = _snap(tmp_path)
    f.write_bytes(b"tampered!")  # change the data, then rewrite the manifest to match it
    path = lake / "_snapshots" / f"{man['snapshot_id']}.json"
    edited = json.loads(path.read_text())
    edited["files"][0]["size"] = f.stat().st_size
    import hashlib

    edited["files"][0]["sha256"] = hashlib.sha256(b"tampered!").hexdigest()
    path.write_text(json.dumps(edited))
    assert verify_snapshot(lake, edited) == []  # the file check alone would pass
    with pytest.raises(SnapshotError, match="does not match its id"):
        load_manifest(lake, man["snapshot_id"])


def test_a_manifest_whose_recorded_id_differs_is_refused(tmp_path):
    lake, _, man = _snap(tmp_path)
    path = lake / "_snapshots" / f"{man['snapshot_id']}.json"
    edited = json.loads(path.read_text()) | {"snapshot_id": "ds-0000000000000000"}
    path.write_text(json.dumps(edited))
    with pytest.raises(SnapshotError, match="does not match its id"):
        load_manifest(lake, man["snapshot_id"])


def test_a_malformed_manifest_is_refused(tmp_path):
    lake, _, man = _snap(tmp_path)
    (lake / "_snapshots" / f"{man['snapshot_id']}.json").write_text('{"files": "nope"}')
    with pytest.raises(SnapshotError):
        load_manifest(lake, man["snapshot_id"])
