"""Budgets and the usage ledger (story E09-S3).

Why this exists: FMP returns no rate-limit or quota headers (probe, 2026-12-21),
and its bandwidth allowance is a trailing-30-day window, not a monthly reset. The
only way to know how much of the allowance is used is to count it ourselves.

Three pieces:

    JobBudget       hard per-job caps on calls and decoded bytes. Checked BEFORE
                    every request; a job at its cap stops, it never raises its own limit.
    UsageLedger     append-only JSONL, one line per request actually sent (every
                    retry attempt counts — each one consumed bandwidth). Gives the
                    trailing-window totals, a pre-flight check that refuses to
                    start a job whose estimate would take usage past a ceiling, and
                    a read-only summary for the usage report (story E17-S1).
    MeteredFetcher  composes a transport with the budget, the ledger and the retry
                    rule. It is a ``paging.Getter``, so a paged fetch is metered
                    request by request.

Bytes are accounted on DECODED size for budgets and the ceiling. Whether FMP
meters decoded or on-the-wire bytes is unverified; decoded is the larger number,
so this errs towards stopping early. Wire bytes are recorded as well.

A ledger that cannot be read in full fails closed: a corrupt line raises, it is
never skipped, because skipping would undercount usage. The ledger never holds
request parameters or credentials.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
import json
import os
from pathlib import Path
import random
import time
from typing import Any

from backtesting.providers.base import (
    FetchRequest,
    ProviderConfigError,
    ProviderError,
    ProviderStop,
)
from backtesting.providers.transport import RawResponse, RetryPolicy, get_with_retry

GB = 10**9  # decimal, so limits are slightly stricter than a GiB reading of the allowance
MB = 10**6


class BudgetExceeded(ProviderStop):
    """A per-job cap or the trailing-window ceiling would be exceeded. Nothing more is sent."""


class LedgerError(ProviderError):
    """The usage ledger is unreadable or malformed. Usage cannot be established; fail closed."""


def format_bytes(n: int) -> str:
    if n >= GB:
        return f"{n / GB:.2f} GB"
    return f"{n / MB:.1f} MB" if n >= MB else f"{n / 1000:.1f} KB"


def _iso_utc(ts: datetime | None) -> str | None:
    return ts.astimezone(UTC).isoformat(timespec="seconds") if ts else None


# ── per-job budget ────────────────────────────────────────────────────────────
@dataclass
class JobBudget:
    max_calls: int
    max_decoded_bytes: int
    calls: int = 0
    decoded_bytes: int = 0
    wire_bytes: int = 0

    def __post_init__(self) -> None:
        if self.max_calls <= 0 or self.max_decoded_bytes <= 0:
            raise ProviderConfigError("a job budget needs positive call and byte caps")

    @property
    def remaining_calls(self) -> int:
        return max(0, self.max_calls - self.calls)

    @property
    def remaining_bytes(self) -> int:
        return max(0, self.max_decoded_bytes - self.decoded_bytes)

    def check(self) -> None:
        """Call before sending. Raises when either cap is already reached."""
        if self.calls >= self.max_calls:
            raise BudgetExceeded(f"job call budget reached ({self.max_calls} calls)")
        if self.decoded_bytes >= self.max_decoded_bytes:
            raise BudgetExceeded(f"job byte budget reached ({format_bytes(self.max_decoded_bytes)})")

    def cap_for(self, requested_cap: int) -> int:
        """The byte cap to give the transport: never more than what the job has left."""
        return min(requested_cap, self.remaining_bytes)

    def record(self, resp: RawResponse) -> None:
        self.calls += 1
        self.decoded_bytes += len(resp.body)
        self.wire_bytes += resp.wire_bytes


# ── usage ledger ──────────────────────────────────────────────────────────────
@dataclass(frozen=True)
class UsageTotals:
    calls: int
    wire_bytes: int
    decoded_bytes: int
    window_start: datetime
    window_days: int
    oldest_in_window: datetime | None
    entries_in_ledger: int


@dataclass(frozen=True)
class Preflight:
    trailing: UsageTotals
    estimate_decoded_bytes: int
    projected_decoded_bytes: int
    ceiling_bytes: int

    @property
    def headroom_bytes(self) -> int:
        return self.ceiling_bytes - self.projected_decoded_bytes


class UsageLedger:
    """Append-only record of provider consumption. One JSON object per line."""

    FIELDS = ("ts_utc", "provider", "dataset", "job_id", "status", "wire_bytes", "decoded_bytes", "truncated")

    def __init__(
        self,
        path: Path,
        *,
        provider: str,
        window_days: int = 30,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ):
        if window_days <= 0:
            raise ProviderConfigError("window_days must be positive")
        self.path = Path(path)
        self.provider = provider
        self.window_days = window_days
        self._clock = clock

    def record(self, dataset: str, resp: RawResponse, *, job_id: str) -> dict[str, Any]:
        """Append one request's consumption. Called for every attempt that was sent."""
        entry = {
            "ts_utc": self._clock().astimezone(UTC).isoformat(timespec="seconds"),
            "provider": self.provider,
            "dataset": dataset,
            "job_id": job_id,
            "status": resp.status,
            "wire_bytes": resp.wire_bytes,
            "decoded_bytes": len(resp.body),
            "truncated": resp.truncated,
        }
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with open(self.path, "a", encoding="utf-8") as fh:  # append-only: never rewritten
            fh.write(json.dumps(entry, sort_keys=True) + "\n")
            fh.flush()
            os.fsync(fh.fileno())
        return entry

    def entries(self) -> Iterator[dict[str, Any]]:
        """Every entry, validated. A malformed line raises ``LedgerError`` (never skipped)."""
        if not self.path.exists():
            return
        try:
            fh = open(self.path, encoding="utf-8")
        except OSError as exc:
            raise LedgerError(
                f"usage ledger {self.path} cannot be read ({exc}); usage cannot be established"
            ) from exc
        with fh:
            for lineno, line in enumerate(fh, start=1):
                if not line.strip():
                    continue
                try:
                    entry = json.loads(line)
                    ts = datetime.fromisoformat(entry["ts_utc"])
                    if ts.tzinfo is None:
                        raise ValueError("timestamp has no timezone")
                    for key in ("wire_bytes", "decoded_bytes"):
                        if not isinstance(entry[key], int) or isinstance(entry[key], bool) or entry[key] < 0:
                            raise ValueError(f"{key} is not a non-negative integer")
                    entry["_ts"] = ts
                except (ValueError, KeyError, TypeError) as exc:
                    raise LedgerError(
                        f"usage ledger {self.path} line {lineno} is malformed ({exc}); "
                        "usage cannot be established — fix the ledger before running a job"
                    ) from exc
                yield entry

    def trailing(self, now: datetime | None = None) -> UsageTotals:
        """Totals for entries newer than ``now - window_days``.

        An entry exactly on the boundary is out. There is no upper bound: an entry
        stamped after ``now`` (possible after a clock change) is still counted, because
        dropping it would undercount usage.
        """
        now = (now or self._clock()).astimezone(UTC)
        start = now - timedelta(days=self.window_days)
        calls = wire = decoded = total = 0
        oldest: datetime | None = None
        for entry in self.entries():
            total += 1
            if entry.get("provider", self.provider) != self.provider:
                continue
            ts = entry["_ts"]
            if ts <= start:
                continue
            calls += 1
            wire += entry["wire_bytes"]
            decoded += entry["decoded_bytes"]
            oldest = ts if oldest is None or ts < oldest else oldest
        return UsageTotals(calls, wire, decoded, start, self.window_days, oldest, total)

    def preflight(
        self, estimate_decoded_bytes: int, *, ceiling_bytes: int, now: datetime | None = None
    ) -> Preflight:
        """Refuse a job whose estimate would take trailing usage past the ceiling."""
        if estimate_decoded_bytes < 0 or ceiling_bytes <= 0:
            raise ProviderConfigError("estimate must be non-negative and the ceiling positive")
        trailing = self.trailing(now)
        projected = trailing.decoded_bytes + estimate_decoded_bytes
        if projected > ceiling_bytes:
            raise BudgetExceeded(
                f"refusing to start: trailing-{self.window_days}-day {self.provider} usage is "
                f"{format_bytes(trailing.decoded_bytes)} (decoded), this job is estimated at "
                f"{format_bytes(estimate_decoded_bytes)}, and together that is "
                f"{format_bytes(projected)} — over the ceiling of {format_bytes(ceiling_bytes)}. "
                "Nothing was sent."
            )
        return Preflight(trailing, estimate_decoded_bytes, projected, ceiling_bytes)

    def summary(
        self,
        *,
        ceiling_bytes: int,
        allowance_bytes: int | None = None,
        days: int | None = None,
        now: datetime | None = None,
        top_jobs: int = 10,
    ) -> dict[str, Any]:
        """A JSON-serialisable report of the last ``days`` days (default: the ledger's window).

        Read-only, one pass over ``entries()``, so a malformed line raises ``LedgerError``.
        Same window rule as ``trailing``: an entry exactly on the boundary is out, and one
        stamped after ``now`` is counted. Days are UTC dates.

        The ``ceiling`` block is always measured over the ledger's own window — the one
        the allowance is defined on — whatever ``days`` is, so a short report cannot make
        the ceiling look further away than it is.
        """
        days = self.window_days if days is None else days
        if days <= 0 or top_jobs <= 0 or ceiling_bytes <= 0 or (allowance_bytes is not None and allowance_bytes <= 0):
            raise ProviderConfigError("days, the ceiling and the allowance must be positive")
        now = (now or self._clock()).astimezone(UTC)
        start = now - timedelta(days=days)
        ceiling_start = now - timedelta(days=self.window_days)

        total = calls = decoded = wire = ceiling_decoded = truncated = 0
        first: datetime | None = None
        last: datetime | None = None
        datasets: dict[str, list[int]] = {}
        daily: dict[str, list[int]] = {}
        jobs: dict[str, list[int]] = {}
        job_span: dict[str, list[datetime]] = {}
        statuses: dict[str, int] = {}
        for entry in self.entries():
            total += 1
            if entry.get("provider", self.provider) != self.provider:
                continue
            ts = entry["_ts"]
            first = ts if first is None or ts < first else first
            last = ts if last is None or ts > last else last
            if ts > ceiling_start:
                ceiling_decoded += entry["decoded_bytes"]
            if ts <= start:
                continue
            calls += 1
            decoded += entry["decoded_bytes"]
            wire += entry["wire_bytes"]
            job_id = str(entry.get("job_id") or "(unknown)")
            for bucket, key in (
                (datasets, str(entry.get("dataset") or "(unknown)")),
                (daily, ts.astimezone(UTC).date().isoformat()),
                (jobs, job_id),
            ):
                row = bucket.setdefault(key, [0, 0, 0])
                row[0] += 1
                row[1] += entry["decoded_bytes"]
                row[2] += entry["wire_bytes"]
            span = job_span.setdefault(job_id, [ts, ts])
            span[0], span[1] = min(span[0], ts), max(span[1], ts)
            status = entry.get("status")
            status_key = "error" if status is None else str(status)
            statuses[status_key] = statuses.get(status_key, 0) + 1
            truncated += 1 if entry.get("truncated") else 0

        def rows(bucket: dict[str, list[int]], label: str) -> list[dict[str, Any]]:
            return [{label: k, "calls": c, "decoded_bytes": d, "wire_bytes": w} for k, (c, d, w) in bucket.items()]

        by_job = sorted(rows(jobs, "job_id"), key=lambda r: (-r["decoded_bytes"], r["job_id"]))[:top_jobs]
        for row in by_job:
            row["first_utc"], row["last_utc"] = (_iso_utc(ts) for ts in job_span[row["job_id"]])
        return {
            "provider": self.provider,
            "window_days": days,
            "window_start_utc": _iso_utc(start),
            "now_utc": _iso_utc(now),
            "entries_in_ledger": total,
            "first_entry_utc": _iso_utc(first),
            "last_entry_utc": _iso_utc(last),
            "totals": {"calls": calls, "decoded_bytes": decoded, "wire_bytes": wire},
            "by_dataset": sorted(rows(datasets, "dataset"), key=lambda r: (-r["decoded_bytes"], r["dataset"])),
            "by_day": sorted(rows(daily, "date"), key=lambda r: r["date"]),
            "by_job": by_job,
            "jobs_in_window": len(jobs),
            "by_status": dict(sorted(statuses.items())),
            "truncated": truncated,
            "ceiling": {
                "window_days": self.window_days,
                "decoded_bytes": ceiling_decoded,
                "ceiling_bytes": ceiling_bytes,
                "used_fraction": ceiling_decoded / ceiling_bytes,
                "remaining_bytes": max(0, ceiling_bytes - ceiling_decoded),
                "allowance_bytes": allowance_bytes,
                "allowance_used_fraction": ceiling_decoded / allowance_bytes if allowance_bytes else None,
                "allowance_remaining_bytes": max(0, allowance_bytes - ceiling_decoded) if allowance_bytes else None,
            },
        }


# ── metered fetching ──────────────────────────────────────────────────────────
class MeteredFetcher:
    """``get(request)`` with budget, ledger and retry applied. Usable as a ``paging.Getter``.

    Every attempt that reaches the transport is counted in the budget and written to
    the ledger, including retries and responses that failed. ``BudgetExceeded`` is
    raised BEFORE a request that the job has no budget for; it is never swallowed.
    """

    def __init__(
        self,
        transport: Any,
        *,
        budget: JobBudget,
        ledger: UsageLedger,
        job_id: str,
        policy: RetryPolicy = RetryPolicy(),
        sleep: Callable[[float], None] = time.sleep,
        rng: Callable[[], float] = random.random,
    ):
        self.transport = transport
        self.budget = budget
        self.ledger = ledger
        self.job_id = job_id
        self.policy = policy
        self._sleep = sleep
        self._rng = rng
        self.last_attempts = 0

    def __call__(self, request: FetchRequest) -> RawResponse:
        attempt = _MeteredAttempt(self, request.dataset)
        resp, attempts = get_with_retry(
            attempt, request.path, request.params, request.cap_bytes,
            policy=self.policy, sleep=self._sleep, rng=self._rng,
        )
        self.last_attempts = attempts
        return resp


class _MeteredAttempt:
    """One dataset's view of the transport: check, send, count, record."""

    def __init__(self, owner: MeteredFetcher, dataset: str):
        self._owner = owner
        self._dataset = dataset

    def get(self, path: str, params: Mapping[str, Any], cap: int) -> RawResponse:
        owner = self._owner
        owner.budget.check()
        resp = owner.transport.get(path, params, owner.budget.cap_for(cap))
        owner.budget.record(resp)
        owner.ledger.record(self._dataset, resp, job_id=owner.job_id)
        return resp
