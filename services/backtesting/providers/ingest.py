"""Resumable ingest job: plan, lock, fetch, checkpoint (story E09-S4).

Layout written under a provider's landing root (for FMP: ``backtest-data/quarantine/fmp``)::

    dataset=<name>/ingest_date=<YYYY-MM-DD>/
        responses/<request_hash>.<json|csv>.gz   one file per accepted response (the checkpoint)
        _manifest.jsonl                          one line per request sent (and per recovered file)
        _runs.jsonl                              one line per run of the job (first run and resumes)
        _summary.json                            the latest run's summary
    .ingest.lock                                 present only while a job is running

Checkpoint rule: a request is identified by ``FetchRequest.request_hash()``. If its
response file exists, the response is replayed from disk and nothing is sent. Paged
fetches therefore resume exactly: replayed pages lead the paging layer to the same
next request it would have made. For that to hold across days, a date-window's upper
bound is pinned to the job's ``ingest_date``, never to "today".

What becomes a checkpoint: only a response the paging layer accepts (HTTP 200, not
truncated, parseable, not an error body). Failures are recorded in the manifest and
are fetched again on the next run.

Crash safety: the response file is written atomically BEFORE its manifest line. If a
run dies between the two, the next run finds the file, replays it, and adds the
missing manifest line marked ``recovered`` — it does not send the request again.

Bodies are stored gzip-compressed (deterministically) and unmodified, except that a
credential echoed by the server is scrubbed. ``sha256`` in the manifest is of the
decoded body as stored.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from datetime import UTC, date, datetime
import gzip
import hashlib
import itertools
import json
import math
import os
from pathlib import Path
from typing import Any
import zlib

from backtesting.eviction import require_local
from backtesting.providers.base import FetchRequest, PlanEstimate, ProviderStop
from backtesting.providers.catalog import CatalogError, DatasetSpec
from backtesting.providers.paging import fetch_paged, inspect_body
from backtesting.providers.transport import RawResponse
from backtesting.providers.usage import MB

RESPONSES_DIR = "responses"
MANIFEST_NAME = "_manifest.jsonl"
RUNS_NAME = "_runs.jsonl"
SUMMARY_NAME = "_summary.json"
LOCK_NAME = ".ingest.lock"
CAP_MARGIN = 1.5  # default per-job caps are this multiple of the estimate
# The key or the subscription was refused. Every later request would be refused too, so the job
# stops at the first one instead of sending one failing request per scope item.
ACCESS_REFUSED_STATUSES = (401, 402, 403)


class JobLocked(ProviderStop):
    """Another ingest job holds the lock. Nothing was sent."""


# ── planning ──────────────────────────────────────────────────────────────────
def expand_scopes(spec: DatasetSpec, sets: Mapping[str, Sequence[Any]]) -> list[dict[str, Any]]:
    """Cross product of the supplied values, one scope item per combination.

    Every key the dataset's ``scope`` declares must be supplied. A date-window dataset
    may also take its ``from``/``to`` bounds. Any other key is an error.
    """
    optional = (spec.from_param, spec.to_param) if spec.paging == "date_window" else ()
    allowed = [*spec.scope, *[k for k in optional if k not in spec.scope]]
    unknown = sorted(set(sets) - set(allowed))
    if unknown:
        raise CatalogError(f"dataset {spec.name!r}: unknown scope keys {unknown} (allowed: {allowed})")
    missing = [k for k in spec.scope if not sets.get(k)]
    if missing:
        raise CatalogError(f"dataset {spec.name!r}: scope values are required for {missing}")
    keys = [k for k in allowed if k in sets]
    for key in keys:
        if not sets[key] or any(v in (None, "") for v in sets[key]):
            raise CatalogError(f"dataset {spec.name!r}: empty value for scope key {key!r}")
    seen: set[str] = set()
    items: list[dict[str, Any]] = []
    for combo in itertools.product(*(sets[k] for k in keys)):
        item = dict(zip(keys, combo, strict=True))
        ident = json.dumps(item, sort_keys=True, default=str)
        if ident not in seen:
            seen.add(ident)
            items.append(item)
    return items


def make_plan(
    spec: DatasetSpec,
    scopes: Sequence[Mapping[str, Any]],
    *,
    max_calls: int | None = None,
    max_decoded_bytes: int | None = None,
) -> PlanEstimate:
    """Estimate a job and set its hard caps. No network, no credential."""
    if spec.est_bytes is None:
        raise CatalogError(f"dataset {spec.name!r} has no est_bytes in the catalog; it cannot be planned")
    if not scopes:
        raise CatalogError(f"dataset {spec.name!r}: nothing to fetch (no scope items)")
    for scope in scopes:
        spec.request(scope)  # raises if a required scope key is missing
    est_calls = len(scopes) * spec.est_requests
    est_bytes = est_calls * spec.est_bytes
    notes = [f"estimate = {len(scopes)} scope item(s) x {spec.est_requests} request(s) x {spec.est_bytes} bytes"]
    if spec.paging != "none":
        notes.append(f"paged ({spec.paging}): the real request count depends on the responses")
    return PlanEstimate(
        dataset=spec.name,
        scopes=tuple(dict(s) for s in scopes),
        est_calls=est_calls,
        est_decoded_bytes=est_bytes,
        max_calls=max_calls if max_calls is not None else max(10, math.ceil(CAP_MARGIN * est_calls)),
        max_decoded_bytes=(
            max_decoded_bytes if max_decoded_bytes is not None else max(MB, math.ceil(CAP_MARGIN * est_bytes))
        ),
        notes=tuple(notes),
    )


def ingest_dir_for(out_root: Path, dataset: str, ingest_date: date) -> Path:
    return Path(out_root) / f"dataset={dataset}" / f"ingest_date={ingest_date.isoformat()}"


# ── lock ──────────────────────────────────────────────────────────────────────
def _pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except (PermissionError, OSError):
        return True
    return True


@contextmanager
def job_lock(lock_path: Path, job_id: str) -> Iterator[None]:
    """Exclusive lock for one provider's landing root. Released on exit, including on error."""
    lock_path = Path(lock_path)
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        fd = os.open(lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        holder: dict[str, Any] = {}
        try:
            holder = json.loads(lock_path.read_text())
        except (OSError, ValueError):
            pass
        pid = holder.get("pid")
        state = "unknown"
        if isinstance(pid, int):
            state = "running" if _pid_alive(pid) else "NOT running (stale lock)"
        raise JobLocked(
            f"another ingest job holds {lock_path} (job {holder.get('job_id')!r}, pid {pid}, {state}). "
            "Nothing was sent. If no job is running, delete the lock file and rerun."
        ) from None
    try:
        with os.fdopen(fd, "w") as fh:
            json.dump({"pid": os.getpid(), "job_id": job_id,
                       "started_utc": datetime.now(UTC).isoformat(timespec="seconds")}, fh)
        yield
    finally:
        try:
            lock_path.unlink()
        except FileNotFoundError:
            pass


# ── job ───────────────────────────────────────────────────────────────────────
@dataclass
class JobSummary:
    job_id: str
    dataset: str
    ingest_date: str
    scopes_total: int
    scopes_complete: int = 0
    scopes_empty: int = 0  # complete with zero rows: recorded, never treated as coverage
    scopes_not_run: int = 0
    scopes_incomplete: list[dict[str, Any]] = field(default_factory=list)
    requests_fetched: int = 0
    requests_replayed: int = 0
    decoded_bytes_fetched: int = 0
    wire_bytes_fetched: int = 0
    rows: int = 0
    stop_reason: str | None = None
    started_utc: str = ""
    finished_utc: str = ""

    @property
    def ok(self) -> bool:
        return self.stop_reason is None and not self.scopes_incomplete and self.scopes_not_run == 0


def _atomic_write(path: Path, data: bytes) -> None:
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "wb") as fh:
        fh.write(data)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, path)


class IngestJob:
    """Fetches one dataset over a list of scope items into one ingest directory.

    ``fetch`` is the network side (normally a ``usage.MeteredFetcher``); it is called only
    for requests that are not already on disk. ``redact`` scrubs a credential from bodies
    and manifest text (a ``credentials.Redactor``).
    """

    def __init__(
        self,
        spec: DatasetSpec,
        ingest_dir: Path,
        fetch: Callable[[FetchRequest], RawResponse],
        redact: Any,
        *,
        ingest_date: date,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ):
        self.spec = spec
        self.ingest_dir = Path(ingest_dir)
        self.responses_dir = self.ingest_dir / RESPONSES_DIR
        self.manifest_path = self.ingest_dir / MANIFEST_NAME
        self.ingest_date = ingest_date
        self.job_id = f"{spec.name}@{ingest_date.isoformat()}"
        self._fetch = fetch
        self._redact = redact
        self._clock = clock
        self._ext = "csv" if spec.content_type == "csv" else "json"
        self._manifested: set[str] = set()
        self._summary: JobSummary | None = None

    # -- checkpoint-aware getter -------------------------------------------------
    def _body_path(self, request_hash: str) -> Path:
        return self.responses_dir / f"{request_hash}.{self._ext}.gz"

    def _load_manifest_hashes(self) -> None:
        self._manifested.clear()
        if not self.manifest_path.exists():
            return
        with open(self.manifest_path, encoding="utf-8") as fh:
            for line in fh:
                try:
                    record = json.loads(line)
                except ValueError:
                    continue  # a torn last line is tolerated here: the body files are the checkpoint
                if record.get("body_file"):
                    self._manifested.add(record.get("request_hash", ""))
        # A run that died mid-write leaves a last line with no newline. Terminate it, so the
        # next appended record starts on its own line instead of being glued to the torn one.
        with open(self.manifest_path, "rb+") as fh:
            fh.seek(0, os.SEEK_END)
            if fh.tell() > 0:
                fh.seek(-1, os.SEEK_END)
                if fh.read(1) != b"\n":
                    fh.write(b"\n")

    def _write_manifest(self, request: FetchRequest, request_hash: str, resp: RawResponse, *,
                        attempts: int, body_file: str | None, stored: bytes | None,
                        rows: int | None, oldest: date | None, newest: date | None,
                        problem: str | None, recovered: bool, echoed: bool) -> None:
        record = {
            "ts_utc": self._clock().astimezone(UTC).isoformat(timespec="seconds"),
            "request_hash": request_hash,
            "dataset": request.dataset,
            "path": request.path,
            "params": dict(request.params),
            "status": resp.status,
            "attempts": attempts,
            "wire_bytes": resp.wire_bytes,
            "decoded_bytes": len(resp.body),
            "truncated": resp.truncated,
            "sha256": hashlib.sha256(stored).hexdigest() if stored is not None else None,
            "body_file": body_file,
            "rows": rows,
            "oldest": oldest.isoformat() if oldest else None,
            "newest": newest.isoformat() if newest else None,
            "problem": problem,
            # what the provider said when it refused (first 200 bytes; the line is redacted below)
            "error_excerpt": (resp.body[:200].decode("utf-8", errors="replace")
                              if problem is not None and stored is None and resp.body else None),
            "recovered": recovered,
            "key_echoed_and_scrubbed": echoed,
        }
        line = self._redact(json.dumps(record, sort_keys=True, default=str))
        with open(self.manifest_path, "a", encoding="utf-8") as fh:
            fh.write(line + "\n")
            fh.flush()
            os.fsync(fh.fileno())
        if body_file:
            self._manifested.add(request_hash)

    def _get(self, request: FetchRequest) -> RawResponse:
        summary = self._summary
        assert summary is not None
        request_hash = request.request_hash()
        body_path = self._body_path(request_hash)
        rel = f"{RESPONSES_DIR}/{body_path.name}"

        if body_path.exists():  # checkpoint hit: replay, send nothing
            try:
                body = gzip.decompress(body_path.read_bytes())
            except (OSError, EOFError, gzip.BadGzipFile, zlib.error) as exc:
                raise ProviderStop(
                    f"the response file {rel} cannot be read ({type(exc).__name__}); it was left in place. "
                    "Move it aside and rerun to fetch that request again") from exc
            replay = RawResponse(200, {}, body, 0, False, 0.0)
            summary.requests_replayed += 1
            if request_hash not in self._manifested:  # the run that wrote it died before the manifest line
                rows, oldest, newest, problem = inspect_body(replay, self.spec)
                self._write_manifest(request, request_hash, replay, attempts=0, body_file=rel, stored=body,
                                     rows=rows, oldest=oldest, newest=newest, problem=problem,
                                     recovered=True, echoed=False)
            return replay

        resp = self._fetch(request)
        attempts = int(getattr(self._fetch, "last_attempts", 1) or 1)
        summary.requests_fetched += 1
        summary.decoded_bytes_fetched += len(resp.body)
        summary.wire_bytes_fetched += resp.wire_bytes

        # Scrub an echoed credential from EVERY body before anything reads it — accepted or not —
        # so neither the paging reason, the error excerpt nor a stored file can carry any part of it.
        scrubbed, echoed = self._redact.scrub(resp.body)
        if echoed:  # what paging sees now must equal what a replay would see later
            resp = RawResponse(resp.status, resp.headers, scrubbed, resp.wire_bytes, resp.truncated,
                               resp.elapsed_s, resp.error)
        rows, oldest, newest, problem = inspect_body(resp, self.spec)
        stored: bytes | None = None
        if problem is None:
            stored = resp.body
            _atomic_write(body_path, gzip.compress(stored, mtime=0))
        self._write_manifest(request, request_hash, resp, attempts=attempts,
                             body_file=rel if stored is not None else None, stored=stored,
                             rows=rows, oldest=oldest, newest=newest, problem=problem,
                             recovered=False, echoed=echoed)
        if resp.rate_limited:
            raise ProviderStop("HTTP 429 received — job stopped; do not auto-resume")
        if resp.status in ACCESS_REFUSED_STATUSES:
            raise ProviderStop(f"HTTP {resp.status} received — the key or the subscription was refused; job stopped. "
                               "Check the credential and the plan before rerunning")
        return resp

    # -- run -----------------------------------------------------------------------
    def run(self, scopes: Sequence[Mapping[str, Any]]) -> JobSummary:
        """Fetch every scope item. A guardrail stop ends the run and is reported, not raised."""
        # A resume reads the manifest and replays every response on disk: stop with a list instead of
        # hanging if iCloud evicted any of them (downloads only with the operator's --hydrate).
        on_disk = sorted(self.responses_dir.glob("*.gz")) if self.responses_dir.is_dir() else []
        require_local([self.manifest_path, *on_disk], root=self.ingest_dir, download_flag="--hydrate")
        self.responses_dir.mkdir(parents=True, exist_ok=True)
        self._load_manifest_hashes()
        summary = JobSummary(self.job_id, self.spec.name, self.ingest_date.isoformat(), len(scopes),
                             started_utc=self._clock().astimezone(UTC).isoformat(timespec="seconds"))
        self._summary = summary
        done = 0
        try:
            for scope in scopes:
                result = fetch_paged(self.spec, scope, self._get, today=self.ingest_date)
                done += 1
                summary.rows += result.total_rows
                if result.complete:
                    summary.scopes_complete += 1
                    if result.total_rows == 0:
                        summary.scopes_empty += 1
                else:
                    summary.scopes_incomplete.append({"scope": dict(scope), "reason": self._redact(result.reason)})
        except ProviderStop as exc:
            summary.stop_reason = self._redact(exc)
        except KeyboardInterrupt:
            summary.stop_reason = "interrupted by operator"
        finally:
            summary.scopes_not_run = len(scopes) - done
            summary.finished_utc = self._clock().astimezone(UTC).isoformat(timespec="seconds")
            text = self._redact(json.dumps(asdict(summary), sort_keys=True, default=str))
            with open(self.ingest_dir / RUNS_NAME, "a", encoding="utf-8") as fh:
                fh.write(text + "\n")
            _atomic_write(self.ingest_dir / SUMMARY_NAME,
                          self._redact(json.dumps(asdict(summary), indent=2, sort_keys=True, default=str)).encode())
        return summary


def count_checkpoints(ingest_dir: Path) -> int:
    """Responses already on disk for a job (what a rerun would not fetch again)."""
    responses = Path(ingest_dir) / RESPONSES_DIR
    return sum(1 for p in responses.glob("*.gz")) if responses.is_dir() else 0
