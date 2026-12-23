"""iCloud-eviction pre-flight for jobs that read files under ``backtest-data/`` (story E17-S3).

``backtest-data/`` sits in an iCloud-synced folder. macOS evicts file contents to save
disk: the directory entry and the size stay, the bytes go. Opening such a "dataless"
file blocks while it downloads, so a job that walks into a few thousand of them stalls
at ~0% CPU with nothing on screen.

The rule this module enforces:

    * a job lists the files it needs and STOPS, naming the evicted ones, before it
      opens any of them
    * it downloads only when the operator passed an explicit flag for that job
      (``download=True`` here); a download is never a side effect of reading

How a file is recognised: the BSD flag ``SF_DATALESS`` in ``st_flags``, the same flag
``ls -lO`` prints as ``dataless`` and ``find -flags +dataless`` matches. Nothing else is
used. ``st_blocks == 0`` with ``st_size > 0`` is NOT a signal: on this machine sparse
files and compressed system files look exactly like that while being fully local
(checked 2026-12-21), so it would raise false alarms. A platform whose ``stat`` result
has no ``st_flags`` has no evicted files as far as this check can tell.

How a file is downloaded: ``brctl download <file>``, once per file. The folder form
(``brctl download <directory>``) silently does nothing, so it is never used, and a
directory is never reported as evicted.

Only ``stat`` is called on the paths given; no file is opened, read or written. Every
side effect (``stat``, the ``brctl`` call, sleeping, the clock) is injectable, so tests
never touch the real system.

Standard library only.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
import os
from pathlib import Path
import stat as stat_module
import subprocess
import time
from typing import Any

from backtesting.providers.base import ProviderError

SF_DATALESS = 0x40000000  # <sys/stat.h>: contents are not on local disk
MAX_LISTED = 20  # paths shown in the message; ``EvictedFilesError.paths`` always has all of them

PathLike = str | os.PathLike[str]
StatFn = Callable[[Any], Any]

_JOB_FLAG = "the job's download flag"
_downloads_allowed = False  # set once by an operator command that was given its download flag


def allow_downloads(allowed: bool) -> None:
    """Record that the operator passed (or did not pass) the job's explicit download flag.

    Process-wide on purpose: a command sets it once from its flag, and every pre-flight in
    that run follows it without the flag being threaded through each function.
    """
    global _downloads_allowed
    _downloads_allowed = bool(allowed)


def downloads_allowed() -> bool:
    return _downloads_allowed
_PER_FILE = "`brctl download <file>` for each one (per file; the folder form does nothing)"


def _display(path: Path, root: PathLike | None) -> str:
    """``path`` relative to ``root`` when it lies under it. Lexical only: nothing is resolved on disk."""
    if root is None:
        return str(path)
    try:
        return str(Path(os.path.abspath(path)).relative_to(os.path.abspath(root)))
    except ValueError:
        return str(path)


class EvictedFilesError(ProviderError):
    """Files a job needs are not on local disk. ``paths`` holds every one of them, in input order."""

    def __init__(self, paths: Iterable[PathLike], *, checked: int, root: PathLike | None = None,
                 reason: str = "nothing was read", advice: str | None = None,
                 download_flag: str | None = None):
        self.paths: list[Path] = [Path(p) for p in paths]
        self.checked = checked
        self.root = Path(root) if root is not None else None
        total = len(self.paths)
        listing = f"First {MAX_LISTED} of {total}" if total > MAX_LISTED else "Evicted"
        if root is not None:
            listing += f" (relative to {root})"
        if advice is None:
            advice = (f"re-run with {download_flag or _JOB_FLAG} to download exactly these files, "
                      f"or run {_PER_FILE}")
        lines = [
            f"{total} of {checked} file(s) are iCloud-evicted (not on local disk); {reason}.",
            f"{listing}:",
            *(f"  {_display(p, root)}" for p in self.paths[:MAX_LISTED]),
            f"To proceed: {advice}.",
        ]
        super().__init__("\n".join(lines))


def is_evicted(path: PathLike, *, stat: StatFn = os.stat) -> bool:
    """True when ``path`` is an existing file whose contents are not on local disk.

    False for a missing or unreachable path (the caller decides what a missing file
    means), for a directory, and on a platform without ``st_flags``.
    """
    try:
        st = stat(path)
    except OSError:
        return False
    flags = getattr(st, "st_flags", None)
    if flags is None or not flags & SF_DATALESS:
        return False
    return not stat_module.S_ISDIR(getattr(st, "st_mode", 0))


def _distinct(paths: Iterable[PathLike]) -> list[Path]:
    return list(dict.fromkeys(Path(p) for p in paths))


def find_evicted(paths: Iterable[PathLike], *, stat: StatFn = os.stat) -> list[Path]:
    """The evicted ones among ``paths``, in input order, each once. Calls ``stat`` only."""
    return [p for p in _distinct(paths) if is_evicted(p, stat=stat)]


def require_local(paths: Iterable[PathLike], *, download: bool | None = None, root: PathLike | None = None,
                  timeout_s: float = 600.0, poll_s: float = 2.0, download_flag: str | None = None,
                  stat: StatFn = os.stat, run: Callable[..., Any] = subprocess.run,
                  sleep: Callable[[float], Any] = time.sleep,
                  clock: Callable[[], float] = time.monotonic) -> list[Path]:
    """Make sure every file in ``paths`` is on local disk before a job opens any of them.

    Returns ``[]`` when nothing is evicted. ``download=None`` (the default) follows what the
    operator's command said through ``allow_downloads``, which is "no" unless a flag was
    passed. Otherwise, with ``download=False``, raises ``EvictedFilesError`` listing the
    evicted files. With
    ``download=True`` it asks iCloud for each evicted file (``brctl download <file>``,
    one call per file), waits until none is evicted or ``timeout_s`` has passed, and
    returns the files it downloaded; on a timeout, or when ``brctl`` is not installed,
    it raises ``EvictedFilesError`` for the files still evicted.

    ``root`` only shortens the paths in the message. ``download_flag`` is the job's own
    flag name (for example ``--hydrate``), quoted in the message so the operator knows
    what to pass.
    """
    files = _distinct(paths)
    evicted = find_evicted(files, stat=stat)
    if not evicted:
        return []
    if download is None:
        download = _downloads_allowed
    if not download:
        raise EvictedFilesError(evicted, checked=len(files), root=root, download_flag=download_flag)
    flag = download_flag or _JOB_FLAG
    for path in evicted:
        try:
            run(["brctl", "download", str(path)], check=False, capture_output=True)
        except FileNotFoundError:
            raise EvictedFilesError(
                evicted, checked=len(files), root=root,
                reason="`brctl` is not available on this machine, so nothing was downloaded and "
                       "nothing was read",
                advice=f"re-run with {flag} on the Mac that syncs this folder, or run {_PER_FILE} there",
            ) from None
    deadline = clock() + timeout_s
    left = find_evicted(evicted, stat=stat)
    while left and clock() < deadline:
        sleep(poll_s)
        left = find_evicted(left, stat=stat)
    if left:
        raise EvictedFilesError(
            left, checked=len(files), root=root,
            reason=f"still not downloaded {timeout_s:g} s after `brctl download` was called for "
                   f"{len(evicted)} file(s); nothing was read",
            advice=f"the downloads may still be running, so re-run with {flag} to wait again, "
                   f"or run {_PER_FILE}",
        )
    return evicted
