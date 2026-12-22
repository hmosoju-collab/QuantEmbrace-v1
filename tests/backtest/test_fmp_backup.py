"""Tests for the offline backup of raw FMP data (story E17-S4, ``scripts/backtest/fmp_backup.py``).

Temp directories only: a fake repository with a fake backtest-data/, a fake home whose
Documents folder stands for the iCloud-synced area, and a destination outside both. Eviction is
simulated by patching ``require_local.__kwdefaults__`` (never subprocess or time).

Run:  python -m pytest tests/backtest/test_fmp_backup.py -q
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
import hashlib
import json
from pathlib import Path
import sys

import pytest

_REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_REPO / "services"))
sys.path.insert(0, str(_REPO / "scripts" / "backtest"))

from backtesting import eviction  # noqa: E402
import fmp_backup  # noqa: E402

T0 = datetime(2026, 12, 22, 10, 0, 0, tzinfo=UTC)


class Env:
    def __init__(self, tmp: Path):
        self.home = tmp / "home"
        self.repo = tmp / "repo"
        self.data = self.repo / "backtest-data"
        self.landing = self.data / "quarantine" / "fmp"
        self.dest = tmp / "external-disk"
        self.dest.mkdir(parents=True)
        (self.home / "Documents").mkdir(parents=True)
        self.ingest = self.landing / "dataset=profile" / "ingest_date=2026-12-21"
        (self.ingest / "responses").mkdir(parents=True)
        (self.ingest / "responses" / "aaa.json.gz").write_bytes(b"\x1f\x8b response-a")
        (self.ingest / "responses" / "bbb.json.gz").write_bytes(b"\x1f\x8b response-b")
        (self.ingest / "_manifest.jsonl").write_text('{"request_hash": "aaa"}\n')
        (self.ingest / "_summary.json").write_text("{}")
        (self.ingest / "responses" / "ccc.json.gz.tmp").write_bytes(b"in flight")
        trials = self.data / "quarantine" / "fmp-trials" / "E05-S1" / "dataset=x" / "ingest_date=2026-12-21"
        trials.mkdir(parents=True)
        (trials / "_manifest.jsonl").write_text("{}\n")
        gov = self.repo / "governance" / "providers"
        gov.mkdir(parents=True)
        (gov / "fmp-usage.jsonl").write_text('{"calls": 1}\n')
        (gov / "fmp-datasets.toml").write_text("# registry\n")
        self.now = T0

    def clock(self):
        return self.now

    def overrides(self, **kw):
        base = {"repo_root": self.repo, "data_root": self.data, "synced": [self.home / "Documents"],
                "clock": self.clock}
        return {**base, **kw}

    def backup(self, dest=None, **kw):
        self.now += timedelta(seconds=1)
        return fmp_backup.backup(dest or self.dest, **self.overrides(**kw))

    @property
    def root(self) -> Path:
        return self.dest.resolve() / fmp_backup.BACKUP_DIRNAME


@pytest.fixture
def env(tmp_path):
    return Env(tmp_path)


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_first_backup_copies_everything_with_a_manifest(env):
    result = env.backup()
    assert result["counts"] == {"copied": 6, "identical": 0, "versioned": 0, "conflicts": 0}
    rel = "quarantine/fmp/dataset=profile/ingest_date=2026-12-21/responses/aaa.json.gz"
    copied = env.root / rel
    assert copied.read_bytes() == (env.ingest / "responses" / "aaa.json.gz").read_bytes()
    assert copied.stat().st_mode & 0o222 == 0  # read-only
    assert (env.root / "governance/providers/fmp-usage.jsonl").is_file()
    assert not (env.root / "quarantine/fmp-trials").exists()  # only with --include-trials
    assert any(s.endswith("ccc.json.gz.tmp") for s in result["skipped"])
    manifest = json.loads(Path(result["manifest_path"]).read_text())
    entry = next(e for e in manifest["files"] if e["source"] == rel)
    assert entry["sha256"] == _sha(copied) and entry["action"] == "copied"
    sidecar = Path(result["manifest_path"] + ".sha256").read_text().split()[0]
    assert sidecar == _sha(Path(result["manifest_path"]))
    assert fmp_backup.verify(env.dest)["problems"] == []


def test_rerun_skips_identical_and_versions_growing_files_without_overwriting(env):
    env.backup()
    first_usage = (env.root / "governance/providers/fmp-usage.jsonl").read_bytes()
    second = env.backup()
    assert second["counts"] == {"copied": 0, "identical": 6, "versioned": 0, "conflicts": 0}

    with open(env.repo / "governance/providers/fmp-usage.jsonl", "a") as fh:
        fh.write('{"calls": 2}\n')
    (env.ingest / "responses" / "ddd.json.gz").write_bytes(b"\x1f\x8b response-d")
    third = env.backup()
    assert third["counts"] == {"copied": 1, "identical": 5, "versioned": 1, "conflicts": 0}
    assert (env.root / "governance/providers/fmp-usage.jsonl").read_bytes() == first_usage  # never overwritten
    versioned = [e for e in third["files"] if e["action"] == "versioned"]
    assert versioned[0]["path"] == f"governance/providers/fmp-usage.jsonl.backup-{third['backup_id']}"
    fourth = env.backup()  # the current version is the one stored beside the base copy: identical, not again
    assert fourth["counts"]["versioned"] == 0 and fourth["counts"]["identical"] == 7
    assert fmp_backup.verify(env.dest)["problems"] == []


def test_a_changed_response_is_a_conflict_and_is_not_copied(env, capsys):
    env.backup()
    response = env.ingest / "responses" / "aaa.json.gz"
    response.write_bytes(b"\x1f\x8b damaged")
    assert fmp_backup.main(["backup", "--dest", str(env.dest)], **env.overrides(clock=lambda: T0 + timedelta(1))) == 2
    out = capsys.readouterr().out
    assert "CONFLICT     quarantine/fmp/dataset=profile/ingest_date=2026-12-21/responses/aaa.json.gz" in out
    kept = env.root / "quarantine/fmp/dataset=profile/ingest_date=2026-12-21/responses/aaa.json.gz"
    assert kept.read_bytes() == b"\x1f\x8b response-a"
    assert not list(kept.parent.glob("aaa.json.gz.backup-*"))


@pytest.mark.parametrize("where", ["repo", "data", "synced", "missing"])
def test_unsafe_destinations_are_refused(env, where):
    dest = {"repo": env.repo / "backups", "data": env.data / "bk", "synced": env.home / "Documents" / "bk",
            "missing": env.dest / "not-mounted"}[where]
    if where != "missing":
        dest.mkdir(parents=True)
    with pytest.raises(fmp_backup.BackupRefused):
        env.backup(dest=dest)
    assert not (dest / fmp_backup.BACKUP_DIRNAME).exists()


def test_refuses_while_a_fetch_holds_the_lock(env):
    (env.landing / ".ingest.lock").write_text("{}")
    with pytest.raises(fmp_backup.BackupRefused, match="fetch holds"):
        env.backup()
    assert not env.root.exists()


def test_refuses_when_the_destination_is_too_small(env):
    with pytest.raises(fmp_backup.BackupRefused, match="free"):
        env.backup(free_bytes=lambda _p: 10)
    assert not env.root.exists()


def test_include_trials(env):
    result = env.backup(include_trials=True)
    assert (env.root / "quarantine/fmp-trials/E05-S1/dataset=x/ingest_date=2026-12-21/_manifest.jsonl").is_file()
    assert result["include_trials"] is True


def test_verify_finds_missing_changed_and_unlisted_files(env, capsys):
    env.backup()
    target = env.root / "quarantine/fmp/dataset=profile/ingest_date=2026-12-21/responses/bbb.json.gz"
    target.chmod(0o644)
    target.write_bytes(b"bit rot")
    (env.root / "governance/providers/fmp-datasets.toml").chmod(0o644)
    (env.root / "governance/providers/fmp-datasets.toml").unlink()
    (env.root / "stray.txt").write_text("x")
    assert fmp_backup.main(["verify", "--dest", str(env.dest)]) == 2
    out = capsys.readouterr().out
    assert "changed: quarantine/fmp/dataset=profile/ingest_date=2026-12-21/responses/bbb.json.gz" in out
    assert "missing: governance/providers/fmp-datasets.toml" in out and "unlisted     stray.txt" in out
    assert "Verdict        FAIL" in out


def test_verify_without_a_backup_is_refused(env, capsys):
    assert fmp_backup.main(["verify", "--dest", str(env.dest)]) == 1
    assert "REFUSED: no backup manifest" in capsys.readouterr().out


# ── iCloud eviction ─────────────────────────────────────────────────────────
@pytest.fixture
def evict(monkeypatch):
    state = {"evicted": set(), "downloads": []}

    class St:
        def __init__(self, flags):
            self.st_flags, self.st_mode = flags, 0o100644

    def fake_stat(path):
        return St(eviction.SF_DATALESS if Path(path) in state["evicted"] else 0)

    def run(argv, **_kwargs):
        state["downloads"].append(Path(argv[-1]))
        state["evicted"].discard(Path(argv[-1]))

    defaults = eviction.require_local.__kwdefaults__
    monkeypatch.setitem(defaults, "stat", fake_stat)
    monkeypatch.setitem(defaults, "run", run)
    monkeypatch.setitem(defaults, "sleep", lambda _s: None)
    monkeypatch.setitem(defaults, "timeout_s", 0.0)
    monkeypatch.setattr(eviction, "_downloads_allowed", False)
    return state


def test_evicted_sources_stop_the_backup_before_anything_is_copied(env, evict, capsys):
    response = env.ingest / "responses" / "bbb.json.gz"
    evict["evicted"].add(response)
    assert fmp_backup.main(["backup", "--dest", str(env.dest)], **env.overrides()) == 1
    out = capsys.readouterr().out
    assert "REFUSED: 1 of 6 file(s) are iCloud-evicted" in out and "--hydrate" in out
    assert not env.root.exists() and evict["downloads"] == []
    assert fmp_backup.main(["backup", "--dest", str(env.dest), "--hydrate"], **env.overrides()) == 0
    assert evict["downloads"] == [response] and eviction.downloads_allowed() is False
