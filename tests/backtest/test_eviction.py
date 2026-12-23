"""Tests for the shared iCloud-eviction pre-flight (story E17-S3).

Acceptance (docs/fmp/14-implementation-roadmap.md §4):
    * a job pointed at evicted files exits with the list instead of hanging
Required tests: flag detection with a patched ``stat``.

Offline and side-effect free: ``stat``, the ``brctl`` call, ``sleep`` and the clock are
fakes, and most paths used here do not exist on disk, so a test that opened a file, ran
``brctl`` or really slept would fail or hang rather than pass.

Run:  python -m pytest tests/backtest/test_eviction.py -q
"""

from __future__ import annotations

from collections.abc import Iterable
import functools
from pathlib import Path
import stat as stat_module
import subprocess
import sys
from types import SimpleNamespace
from typing import Any

import pytest

_REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_REPO / "services"))
sys.path.insert(0, str(_REPO / "scripts" / "backtest"))

from backtesting import eviction as ev  # noqa: E402
from backtesting.providers.base import ProviderError  # noqa: E402
import probe_fmp_api as probe  # noqa: E402

ROOT = Path("/nowhere/backtest-data")  # never created: nothing here may touch the disk

# What os.stat reported on this machine on 2026-12-21 (see the module docstring):
EVICTED = SimpleNamespace(st_flags=0x40000060, st_blocks=0, st_size=23324, st_mode=stat_module.S_IFREG | 0o644)
LOCAL = SimpleNamespace(st_flags=0x40, st_blocks=48, st_size=23967, st_mode=stat_module.S_IFREG | 0o644)
SPARSE_LOCAL = SimpleNamespace(st_flags=0x0, st_blocks=0, st_size=1048576, st_mode=stat_module.S_IFREG | 0o644)
COMPRESSED_LOCAL = SimpleNamespace(st_flags=0x20, st_blocks=0, st_size=19, st_mode=stat_module.S_IFREG | 0o644)
DATALESS_DIR = SimpleNamespace(st_flags=0x40000000, st_blocks=0, st_size=96, st_mode=stat_module.S_IFDIR | 0o755)
NO_FLAGS = SimpleNamespace(st_blocks=0, st_size=23324, st_mode=stat_module.S_IFREG | 0o644)  # e.g. Linux


def paths(count: int, prefix: str = "f") -> list[Path]:
    return [ROOT / "lake" / f"{prefix}{i:03d}.parquet" for i in range(count)]


class FakeDisk:
    """A patched ``stat`` over a table of path → stat result. An unknown path is missing.

    ``arrive_after`` maps a path to the number of ``sleep`` calls after which it stops
    being evicted, which is how a download completing is simulated.
    """

    def __init__(self, table: dict[Path, Any], arrive_after: dict[Path, int] | None = None):
        self.table = dict(table)
        self.arrive_after = dict(arrive_after or {})
        self.stat_calls: list[Path] = []
        self.run_calls: list[list[str]] = []
        self.run_kwargs: list[dict[str, Any]] = []
        self.sleeps: list[float] = []
        self.now = 1000.0

    def stat(self, path: Any) -> Any:
        path = Path(path)
        self.stat_calls.append(path)
        if path not in self.table:
            raise FileNotFoundError(2, "No such file or directory", str(path))
        return self.table[path]

    def run(self, argv: list[str], **kwargs: Any) -> Any:
        self.run_calls.append(list(argv))
        self.run_kwargs.append(kwargs)
        return SimpleNamespace(returncode=0, stdout=b"", stderr=b"")

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds
        for path, after in self.arrive_after.items():
            if len(self.sleeps) >= after:
                self.table[path] = LOCAL

    def clock(self) -> float:
        return self.now

    def kwargs(self) -> dict[str, Any]:
        return {"stat": self.stat, "run": self.run, "sleep": self.sleep, "clock": self.clock}


def disk(evicted: Iterable[Path] = (), local: Iterable[Path] = (), **kwargs: Any) -> FakeDisk:
    return FakeDisk({**dict.fromkeys(evicted, EVICTED), **dict.fromkeys(local, LOCAL)}, **kwargs)


# ── is_evicted ────────────────────────────────────────────────────────────────


def test_the_dataless_flag_marks_a_file_as_evicted():
    assert ev.SF_DATALESS == 0x40000000
    assert ev.is_evicted("a", stat=lambda _p: EVICTED) is True
    assert ev.is_evicted(Path("a"), stat=lambda _p: LOCAL) is False


def test_zero_blocks_alone_is_not_eviction():
    # Sparse files and compressed system files are local and look like this on macOS.
    assert ev.is_evicted("a", stat=lambda _p: SPARSE_LOCAL) is False
    assert ev.is_evicted("a", stat=lambda _p: COMPRESSED_LOCAL) is False


def test_a_platform_without_st_flags_reports_nothing_evicted():
    assert ev.is_evicted("a", stat=lambda _p: NO_FLAGS) is False
    assert ev.find_evicted(paths(3), stat=lambda _p: NO_FLAGS) == []


def test_a_missing_file_is_not_evicted_and_does_not_raise():
    fake = disk()
    assert ev.is_evicted(ROOT / "absent.parquet", stat=fake.stat) is False

    def denied(_path: Any) -> Any:
        raise PermissionError(13, "Permission denied")

    assert ev.is_evicted("a", stat=denied) is False  # the job's own open reports it


def test_a_dataless_directory_is_not_reported_as_an_evicted_file():
    assert ev.is_evicted(ROOT / "lake", stat=lambda _p: DATALESS_DIR) is False


def test_is_evicted_on_real_files_does_not_need_a_fake(tmp_path):
    local = tmp_path / "local.bin"
    local.write_bytes(b"x" * 10)
    assert ev.is_evicted(local) is False
    assert ev.is_evicted(tmp_path / "absent.bin") is False
    assert ev.is_evicted(tmp_path) is False


# ── find_evicted ──────────────────────────────────────────────────────────────


def test_find_evicted_keeps_input_order_and_reports_each_path_once():
    a, b, c, d = paths(4)
    fake = disk(evicted=[a, c, d], local=[b])
    assert ev.find_evicted([d, b, a, str(c), a], stat=fake.stat) == [d, a, c]


def test_find_evicted_only_calls_stat_and_never_opens_a_file(monkeypatch):
    files = paths(5)
    fake = disk(evicted=files[:2], local=files[2:4])  # files[4] is missing
    assert not any(p.exists() for p in files)  # none exists, so an open() would raise

    def no_open(*_a: Any, **_k: Any) -> Any:
        raise AssertionError("the pre-flight opened a file")

    monkeypatch.setattr("builtins.open", no_open)
    monkeypatch.setattr("os.open", no_open)
    assert ev.find_evicted(files, stat=fake.stat) == files[:2]
    assert fake.stat_calls == files
    assert fake.run_calls == [] and fake.sleeps == []


# ── require_local: the default is to list and stop ────────────────────────────


def test_nothing_evicted_returns_empty_and_runs_nothing():
    files = paths(4)
    fake = disk(local=files[:3])  # one missing: not this check's business
    assert ev.require_local(files, **fake.kwargs()) == []
    assert ev.require_local(files, download=True, **fake.kwargs()) == []
    assert ev.require_local([], download=True, **fake.kwargs()) == []
    assert fake.run_calls == [] and fake.sleeps == []


def test_evicted_files_stop_the_job_with_the_list_and_the_count():
    files = paths(5)
    fake = disk(evicted=[files[3], files[1]], local=[files[0], files[2], files[4]])
    with pytest.raises(ev.EvictedFilesError) as caught:
        ev.require_local(files, **fake.kwargs())
    err = caught.value
    assert isinstance(err, ProviderError)  # operator commands print "REFUSED: <message>" and exit 1
    assert err.paths == [files[1], files[3]] and err.checked == 5
    message = str(err)
    assert message.startswith("2 of 5 file(s) are iCloud-evicted")
    assert str(files[1]) in message and str(files[3]) in message
    assert str(files[0]) not in message
    assert "the job's download flag" in message
    assert "brctl download <file>" in message and "folder form does nothing" in message
    assert fake.run_calls == [] and fake.sleeps == []  # no download without the flag


def test_the_message_shows_paths_relative_to_root_and_names_the_jobs_flag():
    files = paths(3)
    outside = Path("/elsewhere/x.parquet")
    fake = disk(evicted=[*files, outside])
    with pytest.raises(ev.EvictedFilesError) as caught:
        ev.require_local([*files, outside], root=ROOT, download_flag="--hydrate", **fake.kwargs())
    lines = str(caught.value).splitlines()
    assert lines[0].startswith("4 of 4 file(s)")
    assert lines[1] == f"Evicted (relative to {ROOT}):"
    assert lines[2:6] == ["  lake/f000.parquet", "  lake/f001.parquet", "  lake/f002.parquet",
                          "  /elsewhere/x.parquet"]  # not under root: shown as given
    assert "re-run with --hydrate" in lines[6]
    assert caught.value.paths == [*files, outside]  # .paths stays absolute


def test_only_the_first_twenty_are_listed_but_paths_has_them_all():
    files = paths(45)
    fake = disk(evicted=files[:30], local=files[30:])
    with pytest.raises(ev.EvictedFilesError) as caught:
        ev.require_local(files, root=ROOT, **fake.kwargs())
    message = str(caught.value)
    assert message.startswith("30 of 45 file(s)")
    assert f"First 20 of 30 (relative to {ROOT}):" in message
    listed = [line.strip() for line in message.splitlines() if line.startswith("  ")]
    assert listed == [f"lake/f{i:03d}.parquet" for i in range(20)]
    assert caught.value.paths == files[:30]


# ── require_local: download only on the explicit flag ─────────────────────────


def test_download_calls_brctl_once_per_file_and_never_on_a_directory():
    files = paths(4)
    fake = FakeDisk({files[0]: EVICTED, files[1]: LOCAL, files[2]: EVICTED, files[3]: EVICTED,
                     ROOT / "lake": DATALESS_DIR},
                    arrive_after=dict.fromkeys(files, 1))
    done = ev.require_local([*files, ROOT / "lake", files[0]], download=True, **fake.kwargs())
    assert done == [files[0], files[2], files[3]]
    assert fake.run_calls == [["brctl", "download", str(p)] for p in done]
    assert all(k == {"check": False, "capture_output": True} for k in fake.run_kwargs)
    targets = [Path(argv[-1]) for argv in fake.run_calls]
    assert ROOT / "lake" not in targets and ROOT not in targets
    assert all(fake.table[t].st_mode & stat_module.S_IFREG for t in targets)


def test_download_waits_until_every_file_is_local():
    a, b, c = paths(3)
    fake = disk(evicted=[a, b, c], arrive_after={a: 1, b: 3, c: 2})
    assert ev.require_local([a, b, c], download=True, poll_s=2.0, **fake.kwargs()) == [a, b, c]
    assert fake.sleeps == [2.0, 2.0, 2.0]  # stopped as soon as the last one arrived
    assert len(fake.run_calls) == 3  # brctl is not called again while waiting


def test_files_already_local_after_brctl_need_no_wait():
    (a,) = paths(1)
    fake = disk(evicted=[a])

    def run(argv: list[str], **kwargs: Any) -> Any:
        fake.table[Path(argv[-1])] = LOCAL
        return fake.run(argv, **kwargs)

    assert ev.require_local([a], download=True, **{**fake.kwargs(), "run": run}) == [a]
    assert fake.sleeps == []


def test_a_timeout_reports_the_files_still_evicted():
    a, b, c, d = paths(4)
    fake = disk(evicted=[a, b, c], local=[d], arrive_after={b: 2})
    with pytest.raises(ev.EvictedFilesError) as caught:
        ev.require_local([a, b, c, d], download=True, timeout_s=10.0, poll_s=2.0, root=ROOT,
                         download_flag="--hydrate", **fake.kwargs())
    assert caught.value.paths == [a, c] and caught.value.checked == 4
    message = str(caught.value)
    assert message.startswith("2 of 4 file(s) are iCloud-evicted")
    assert "still not downloaded 10 s after `brctl download` was called for 3 file(s)" in message
    assert "lake/f000.parquet" in message and "lake/f002.parquet" in message
    assert "lake/f001.parquet" not in message  # it arrived
    assert "re-run with --hydrate to wait again" in message
    assert fake.sleeps == [2.0] * 5  # 10 s of waiting, then it gave up
    assert len(fake.run_calls) == 3


def test_a_machine_without_brctl_gets_a_clear_refusal():
    files = paths(2)
    fake = disk(evicted=files)

    def no_brctl(argv: list[str], **_kwargs: Any) -> Any:
        raise FileNotFoundError(2, "No such file or directory", argv[0])

    with pytest.raises(ev.EvictedFilesError) as caught:
        ev.require_local(files, download=True, **{**fake.kwargs(), "run": no_brctl})
    assert caught.value.paths == files
    assert "`brctl` is not available on this machine" in str(caught.value)
    assert "nothing was downloaded" in str(caught.value)
    assert fake.sleeps == []


def test_the_defaults_are_the_real_system_calls_and_download_is_off():
    import inspect
    import os
    import time

    params = inspect.signature(ev.require_local).parameters
    assert params["download"].default is None and ev.downloads_allowed() is False  # None = follow the operator's flag
    assert params["stat"].default is os.stat and params["run"].default is subprocess.run
    assert params["sleep"].default is time.sleep and params["clock"].default is time.monotonic
    assert params["timeout_s"].default == 600.0 and params["poll_s"].default == 2.0
    assert all(params[name].kind is inspect.Parameter.KEYWORD_ONLY for name in params if name != "paths")


def test_the_operators_flag_decides_when_a_call_site_does_not(monkeypatch):
    path = Path("a.parquet")
    fake = disk(evicted=[path], arrive_after={path: 1})
    with pytest.raises(ev.EvictedFilesError):  # no flag given: stop with the list, download nothing
        ev.require_local([path], **fake.kwargs())
    assert fake.run_calls == []
    monkeypatch.setattr(ev, "_downloads_allowed", False)  # restored after the test
    ev.allow_downloads(True)  # what a command does when it was given --hydrate
    assert ev.downloads_allowed() is True
    with pytest.raises(ev.EvictedFilesError):  # an explicit False at the call site still wins
        ev.require_local([path], download=False, **fake.kwargs())
    assert fake.run_calls == []
    assert ev.require_local([path], **fake.kwargs()) == [path]  # now it downloads exactly that file
    assert fake.run_calls == [["brctl", "download", "a.parquet"]]


# ── the probe's crosscheck uses the shared check ──────────────────────────────


def test_probe_crosscheck_exits_with_the_list_instead_of_hanging(monkeypatch):
    files = [probe._REPO / "backtest-data" / "lake" / f"f{i}.parquet" for i in range(3)]
    fake = FakeDisk({files[0]: EVICTED, files[1]: LOCAL, files[2]: EVICTED})
    monkeypatch.setattr(probe, "require_local", functools.partial(ev.require_local, **fake.kwargs()))
    with pytest.raises(SystemExit) as caught:
        probe._ensure_local(files, hydrate=False)
    message = str(caught.value.code)
    assert message.startswith("REFUSED: 2 of 3 file(s) are iCloud-evicted")
    assert "backtest-data/lake/f0.parquet" in message and "backtest-data/lake/f2.parquet" in message
    assert str(probe._REPO / "backtest-data" / "lake" / "f0.parquet") not in message  # relative to the repository
    assert "re-run with --hydrate" in message and "Nothing was compared." in message
    assert fake.run_calls == []


def test_probe_hydrate_downloads_exactly_the_evicted_files(monkeypatch):
    files = [probe._REPO / "backtest-data" / "lake" / f"f{i}.parquet" for i in range(3)]
    fake = FakeDisk({files[0]: EVICTED, files[1]: LOCAL, files[2]: EVICTED},
                    arrive_after={files[0]: 1, files[2]: 1})
    monkeypatch.setattr(probe, "require_local", functools.partial(ev.require_local, **fake.kwargs()))
    assert probe._ensure_local(files, hydrate=True) is None
    assert fake.run_calls == [["brctl", "download", str(files[0])], ["brctl", "download", str(files[2])]]


def test_probe_has_no_eviction_check_of_its_own():
    source = (_REPO / "scripts" / "backtest" / "probe_fmp_api.py").read_text(encoding="utf-8")
    assert "from backtesting.eviction import" in source
    assert "SF_DATALESS" not in source and "st_flags" not in source and '"brctl"' not in source


# ── packaging ─────────────────────────────────────────────────────────────────


def test_the_module_needs_only_the_standard_library():
    code = (
        f"import sys; sys.path.insert(0, r'{_REPO / 'services'}');"
        "from backtesting import eviction as ev;"
        "assert ev.require_local([r'/nowhere/x.parquet']) == [];"
        "assert ev.find_evicted([]) == [];"
        "bad = sorted(m for m in ('pandas','numpy','pyarrow','requests','boto3','qe') if m in sys.modules);"
        "print(bad); sys.exit(1 if bad else 0)"
    )
    out = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stdout + out.stderr
