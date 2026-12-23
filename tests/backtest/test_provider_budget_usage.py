"""Tests for per-job budgets and the usage ledger (ADR-048, story E09-S3), and for the
usage report over the ledger (story E17-S1).

Acceptance (docs/fmp/14-implementation-roadmap.md §4):
    * ledger totals equal the sum of manifest sizes for a test run
    * a job over the ceiling is refused with a clear message

Also: trailing-window arithmetic across the 30-day boundary, a hard stop in the
middle of a job, every retry attempt being metered, and a corrupt ledger failing
closed. The usage report: summary arithmetic, its window, the ceiling fractions, and
the ``fmp_ingest.py usage`` command in text and JSON form, which reads the ledger
only. Offline — a scripted transport and a temp ledger. No FMP call, no key.

Run:  python -m pytest tests/backtest/test_provider_budget_usage.py -q
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
import json
from pathlib import Path
import socket
import sys

import pytest

_REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_REPO / "services"))
sys.path.insert(0, str(_REPO / "scripts" / "backtest"))

from backtesting.providers import fmp  # noqa: E402
from backtesting.providers.base import FetchRequest, ProviderConfigError, ProviderStop  # noqa: E402
from backtesting.providers.catalog import DatasetSpec  # noqa: E402
from backtesting.providers.paging import fetch_paged  # noqa: E402
from backtesting.providers.transport import RawResponse  # noqa: E402
from backtesting.providers.usage import (  # noqa: E402
    GB,
    MB,
    BudgetExceeded,
    JobBudget,
    LedgerError,
    MeteredFetcher,
    UsageLedger,
    format_bytes,
)
import fmp_ingest  # noqa: E402

NOW = datetime(2026, 12, 21, 12, 0, tzinfo=UTC)


class _Clock:
    def __init__(self, now: datetime = NOW):
        self.now = now

    def __call__(self) -> datetime:
        return self.now


def _resp(decoded: int, wire: int | None = None, status: int | None = 200, *, error=None, truncated=False):
    return RawResponse(status, {}, b"x" * decoded, decoded // 4 if wire is None else wire, truncated, 0.0, error)


class _Transport:
    """Returns scripted responses in order (repeating the last) and records what it was asked."""

    def __init__(self, *responses: RawResponse):
        self.responses, self.calls = list(responses), []

    def get(self, path, params, cap):
        self.calls.append({"path": path, "params": dict(params), "cap": cap})
        resp = self.responses[min(len(self.calls), len(self.responses)) - 1]
        if len(resp.body) > cap:  # behave like the real transport under a byte cap
            return RawResponse(resp.status, {}, resp.body[:cap], resp.wire_bytes, True, 0.0)
        return resp


def _ledger(tmp_path, clock=None) -> UsageLedger:
    return UsageLedger(tmp_path / "governance" / "providers" / "usage.jsonl", provider="fmp", clock=clock or _Clock())


def _fetcher(transport, ledger, *, max_calls=100, max_bytes=10 * MB, job_id="job-1") -> MeteredFetcher:
    return MeteredFetcher(
        transport, budget=JobBudget(max_calls, max_bytes), ledger=ledger, job_id=job_id,
        sleep=lambda _s: None, rng=lambda: 0.0,
    )


def _req(dataset="splits", **params) -> FetchRequest:
    return FetchRequest(dataset, dataset, params or {"symbol": "AAPL"})


# ── acceptance ───────────────────────────────────────────────────────────────
def test_acceptance_ledger_totals_equal_the_sum_of_manifest_sizes(tmp_path):
    sizes = [(1200, 300), (50_000, 9_000), (0, 0), (7, 7), (250_000, 31_000)]
    transport = _Transport(*[_resp(d, w) for d, w in sizes])
    ledger = _ledger(tmp_path)
    fetch = _fetcher(transport, ledger)

    manifest = []  # what a job's manifest would hold: one record per response received
    for i in range(len(sizes)):
        resp = fetch(_req(symbol=f"S{i}"))
        manifest.append({"decoded": len(resp.body), "wire": resp.wire_bytes})

    totals = ledger.trailing()
    assert totals.calls == len(manifest) == fetch.budget.calls == 5
    assert totals.decoded_bytes == sum(m["decoded"] for m in manifest) == fetch.budget.decoded_bytes == 301_207
    assert totals.wire_bytes == sum(m["wire"] for m in manifest) == fetch.budget.wire_bytes == 40_307
    assert totals.entries_in_ledger == 5 and totals.oldest_in_window == NOW


def test_acceptance_job_over_the_ceiling_is_refused_with_a_clear_message(tmp_path):
    ledger = _ledger(tmp_path)
    fetch = _fetcher(_Transport(_resp(4 * MB)), ledger)
    for _ in range(2):
        fetch(_req())  # 8 MB already used in the window
    with pytest.raises(BudgetExceeded) as err:
        ledger.preflight(3 * MB, ceiling_bytes=10 * MB)
    message = str(err.value)
    for expected in ("refusing to start", "trailing-30-day", "8.0 MB", "3.0 MB", "11.0 MB", "ceiling of 10.0 MB", "Nothing was sent"):
        assert expected in message, (expected, message)
    assert issubclass(BudgetExceeded, ProviderStop)


def test_preflight_passes_up_to_the_ceiling_and_reports_headroom(tmp_path):
    ledger = _ledger(tmp_path)
    _fetcher(_Transport(_resp(4 * MB)), ledger)(_req())
    ok = ledger.preflight(6 * MB, ceiling_bytes=10 * MB)  # exactly at the ceiling is allowed
    assert (ok.projected_decoded_bytes, ok.headroom_bytes, ok.trailing.decoded_bytes) == (10 * MB, 0, 4 * MB)
    assert ledger.preflight(0, ceiling_bytes=10 * MB).headroom_bytes == 6 * MB
    with pytest.raises(BudgetExceeded):
        ledger.preflight(6 * MB + 1, ceiling_bytes=10 * MB)
    for bad in ({"estimate_decoded_bytes": -1, "ceiling_bytes": 1}, {"estimate_decoded_bytes": 1, "ceiling_bytes": 0}):
        with pytest.raises(ProviderConfigError):
            ledger.preflight(**bad)


# ── trailing-window arithmetic ───────────────────────────────────────────────
def test_trailing_window_across_the_30_day_boundary(tmp_path):
    clock = _Clock()
    ledger = _ledger(tmp_path, clock)
    stamps = {
        "31 days ago": NOW - timedelta(days=31),
        "exactly 30 days ago": NOW - timedelta(days=30),
        "30 days minus 1 second": NOW - timedelta(days=30) + timedelta(seconds=1),
        "yesterday": NOW - timedelta(days=1),
        "now": NOW,
    }
    for i, ts in enumerate(stamps.values()):
        clock.now = ts
        ledger.record("eod_full", _resp(10 ** (i + 1), 1), job_id="j")
    clock.now = NOW

    totals = ledger.trailing()
    assert totals.calls == 3 and totals.entries_in_ledger == 5  # the boundary entry itself is out
    assert totals.decoded_bytes == 1_000 + 10_000 + 100_000
    assert totals.window_start == NOW - timedelta(days=30)
    assert totals.oldest_in_window == stamps["30 days minus 1 second"]

    # usage is released gradually as entries age out — not on a calendar month
    assert ledger.trailing(NOW + timedelta(seconds=1)).decoded_bytes == 10_000 + 100_000
    assert ledger.trailing(NOW + timedelta(days=29)).decoded_bytes == 100_000
    assert ledger.trailing(NOW + timedelta(days=30)).decoded_bytes == 0
    # an entry stamped after "now" (clock change) is still counted: never undercount
    assert ledger.trailing(NOW - timedelta(days=2)).calls == 5


def test_missing_ledger_means_zero_usage_and_other_providers_are_not_counted(tmp_path):
    ledger = _ledger(tmp_path)
    assert not ledger.path.exists()
    empty = ledger.trailing()
    assert (empty.calls, empty.decoded_bytes, empty.oldest_in_window, empty.entries_in_ledger) == (0, 0, None, 0)
    ledger.record("splits", _resp(500), job_id="j")
    other = UsageLedger(ledger.path, provider="other", clock=_Clock())
    other.record("x", _resp(900), job_id="j")
    assert ledger.trailing().decoded_bytes == 500 and other.trailing().decoded_bytes == 900
    assert ledger.trailing().entries_in_ledger == 2


# ── ledger file properties ───────────────────────────────────────────────────
def test_ledger_is_append_only_and_holds_no_parameters_or_credentials(tmp_path):
    ledger = _ledger(tmp_path)
    fetch = _fetcher(_Transport(_resp(100, 30)), ledger)
    fetch(_req(symbol="AAPL", apikey_like="SECRET-VALUE-123456"))
    first = ledger.path.read_bytes()
    fetch(_req(symbol="MSFT"))
    after = ledger.path.read_bytes()
    assert after.startswith(first) and after.count(b"\n") == 2  # earlier bytes untouched
    for line in after.decode().splitlines():
        entry = json.loads(line)
        assert tuple(sorted(entry)) == tuple(sorted(UsageLedger.FIELDS))
        assert entry["ts_utc"].endswith("+00:00") and entry["provider"] == "fmp" and entry["job_id"] == "job-1"
    assert b"SECRET-VALUE" not in after and b"AAPL" not in after and b"symbol" not in after


@pytest.mark.parametrize(
    "bad_line",
    [
        "{not json",
        json.dumps({"ts_utc": "2026-12-21T12:00:00+00:00", "wire_bytes": 1}),  # missing decoded_bytes
        json.dumps({"ts_utc": "2026-12-21T12:00:00", "wire_bytes": 1, "decoded_bytes": 1}),  # naive timestamp
        json.dumps({"ts_utc": "yesterday", "wire_bytes": 1, "decoded_bytes": 1}),
        json.dumps({"ts_utc": "2026-12-21T12:00:00+00:00", "wire_bytes": -5, "decoded_bytes": 1}),
        json.dumps({"ts_utc": "2026-12-21T12:00:00+00:00", "wire_bytes": 1, "decoded_bytes": "9"}),
        '{"ts_utc": "2026-12-21T12:00:00+00:00", "wire_bytes": 1, "decod',  # torn final line
    ],
)
def test_a_corrupt_ledger_fails_closed_instead_of_undercounting(tmp_path, bad_line):
    ledger = _ledger(tmp_path)
    ledger.record("splits", _resp(100), job_id="j")
    with open(ledger.path, "a") as fh:
        fh.write(bad_line + "\n")
    with pytest.raises(LedgerError, match="line 2"):
        ledger.trailing()
    with pytest.raises(LedgerError):
        ledger.preflight(1, ceiling_bytes=GB)  # a job cannot start on an unreadable ledger


def test_blank_lines_are_tolerated(tmp_path):
    ledger = _ledger(tmp_path)
    ledger.record("splits", _resp(100), job_id="j")
    with open(ledger.path, "a") as fh:
        fh.write("\n\n")
    ledger.record("splits", _resp(100), job_id="j")
    assert ledger.trailing().calls == 2


# ── per-job budget and hard stops ────────────────────────────────────────────
def test_hard_stop_mid_job_on_the_call_budget(tmp_path):
    days = [date(1990, 1, 1) + timedelta(days=i) for i in range(12_000)]

    class _Daily:
        calls = 0

        def get(self, path, params, cap):
            type(self).calls += 1
            lo, hi = date.fromisoformat(params["from"]), date.fromisoformat(params["to"])
            rows = sorted((d for d in days if lo <= d <= hi), reverse=True)[:5000]
            body = json.dumps([{"date": d.isoformat()} for d in rows]).encode()
            return RawResponse(200, {}, body, len(body) // 7, False, 0.0)

    spec = DatasetSpec(name="eod_full", path="historical-price-eod/full", markets=("US",), scope=("symbol",),
                       paging="date_window", row_cap=5000, history_start=date(1980, 1, 1))
    ledger = _ledger(tmp_path)
    fetch = _fetcher(_Daily(), ledger, max_calls=2, max_bytes=GB)
    with pytest.raises(BudgetExceeded, match="call budget reached \\(2 calls\\)"):
        fetch_paged(spec, {"symbol": "AAPL"}, fetch, today=days[-1])  # needs three windows
    assert _Daily.calls == 2  # the third request was never sent
    assert ledger.trailing().calls == 2 and fetch.budget.remaining_calls == 0


def test_byte_budget_shrinks_the_cap_then_stops(tmp_path):
    transport = _Transport(_resp(600))
    ledger = _ledger(tmp_path)
    fetch = _fetcher(transport, ledger, max_bytes=1000)
    first = fetch(_req())
    second = fetch(_req())  # only 400 bytes of budget left: the transport is capped to that
    assert (len(first.body), first.truncated) == (600, False)
    assert (len(second.body), second.truncated, transport.calls[1]["cap"]) == (400, True, 400)
    with pytest.raises(BudgetExceeded, match="byte budget reached"):
        fetch(_req())
    assert len(transport.calls) == 2 and fetch.budget.decoded_bytes == 1000 == ledger.trailing().decoded_bytes


def test_every_retry_attempt_is_metered(tmp_path):
    transport = _Transport(_resp(10, status=500), _resp(20, status=None, error="TimeoutError: x"), _resp(300))
    ledger = _ledger(tmp_path)
    fetch = _fetcher(transport, ledger)
    resp = fetch(_req())
    assert resp.status == 200 and fetch.last_attempts == 3
    assert fetch.budget.calls == 3 == ledger.trailing().calls and ledger.trailing().decoded_bytes == 330
    statuses = [json.loads(line)["status"] for line in ledger.path.read_text().splitlines()]
    assert statuses == [500, None, 200]


def test_budget_stops_a_retry_loop_too(tmp_path):
    transport = _Transport(_resp(10, status=500))
    fetch = _fetcher(transport, _ledger(tmp_path), max_calls=2)
    with pytest.raises(BudgetExceeded):
        fetch(_req())  # third attempt would exceed the call budget
    assert len(transport.calls) == 2


def test_a_429_is_recorded_once_and_returned(tmp_path):
    transport = _Transport(_resp(2, status=429))
    ledger = _ledger(tmp_path)
    fetch = _fetcher(transport, ledger)
    resp = fetch(_req())
    assert resp.rate_limited and fetch.last_attempts == 1 and ledger.trailing().calls == 1


def test_job_budget_rules():
    budget = JobBudget(max_calls=2, max_decoded_bytes=100)
    budget.check()
    assert budget.cap_for(1000) == 100 and budget.cap_for(40) == 40
    budget.record(_resp(60, 15))
    assert (budget.calls, budget.remaining_calls, budget.remaining_bytes, budget.wire_bytes) == (1, 1, 40, 15)
    budget.record(_resp(60, 15))
    assert budget.remaining_bytes == 0
    with pytest.raises(BudgetExceeded):
        budget.check()
    for bad in ((0, 10), (10, 0), (-1, 10)):
        with pytest.raises(ProviderConfigError):
            JobBudget(*bad)
    with pytest.raises(ProviderConfigError):
        UsageLedger(Path("x"), provider="fmp", window_days=0)


# ── FMP wiring ───────────────────────────────────────────────────────────────
def test_fmp_ledger_location_and_ceiling():
    assert fmp.USAGE_LEDGER_PATH == _REPO / "governance" / "providers" / "fmp-usage.jsonl"
    assert fmp.BANDWIDTH_ALLOWANCE_BYTES == 150 * GB and fmp.DEFAULT_CEILING_BYTES == 75 * GB
    ledger = fmp.usage_ledger()
    assert (ledger.path, ledger.provider, ledger.window_days) == (fmp.USAGE_LEDGER_PATH, "fmp", 30)
    assert format_bytes(75 * GB) == "75.00 GB" and format_bytes(125_300_000) == "125.3 MB"


def test_tests_do_not_write_the_real_ledger(tmp_path):
    before = fmp.USAGE_LEDGER_PATH.read_bytes() if fmp.USAGE_LEDGER_PATH.exists() else None
    fmp.usage_ledger(tmp_path / "scratch.jsonl").record("splits", _resp(10), job_id="t")
    after = fmp.USAGE_LEDGER_PATH.read_bytes() if fmp.USAGE_LEDGER_PATH.exists() else None
    assert before == after


# ── usage report (E17-S1) ────────────────────────────────────────────────────
def _line(ts, dataset, job_id, decoded, wire, status=200, truncated=False) -> str:
    return json.dumps({"dataset": dataset, "decoded_bytes": decoded, "job_id": job_id, "provider": "fmp",
                       "status": status, "truncated": truncated, "ts_utc": ts, "wire_bytes": wire}, sort_keys=True)


# NOW is 2026-12-21T12:00Z, so the 30-day window opens at 2026-11-21T12:00Z.
_REPORT_LINES = [
    _line("2026-11-01T10:00:00+00:00", "profile", "profile@2026-11-01", 5_000_000, 1_000_000),  # outside the window
    _line("2026-12-20T05:29:59+05:30", "profile", "profile@2026-12-19", 3_000, 1_500),  # 23:59:59Z on the 19th
    _line("2026-12-20T00:00:00+00:00", "profile", "profile@2026-12-19", 2_000, 1_000),
    _line("2026-12-20T08:00:00+00:00", "eod_full", "eod_full@2026-12-20", 1_000_000, 200_000, truncated=True),
    _line("2026-12-20T08:00:05+00:00", "eod_full", "eod_full@2026-12-20", 50, 50, status=429),
    _line("2026-12-20T08:00:09+00:00", "eod_full", "eod_full@2026-12-20", 0, 0, status=None),  # a request that failed
    _line("2026-12-22T01:00:00+00:00", "eod_full", "eod_full@2026-12-20", 500_000, 100_000),  # stamped after NOW
]


def _report_ledger(tmp_path, lines=_REPORT_LINES) -> UsageLedger:
    ledger = _ledger(tmp_path)
    ledger.path.parent.mkdir(parents=True)
    ledger.path.write_text("".join(line + "\n" for line in lines))
    return ledger


def test_summary_arithmetic_on_a_hand_built_ledger(tmp_path):
    report = _report_ledger(tmp_path).summary(ceiling_bytes=2_000_000, allowance_bytes=4_000_000)
    assert report == json.loads(json.dumps(report))  # plain JSON types only
    assert (report["provider"], report["window_days"]) == ("fmp", 30)
    assert (report["window_start_utc"], report["now_utc"]) == ("2026-11-21T12:00:00+00:00", "2026-12-21T12:00:00+00:00")
    # the ledger line is about the whole file, not the window
    assert report["entries_in_ledger"] == 7
    assert (report["first_entry_utc"], report["last_entry_utc"]) == ("2026-11-01T10:00:00+00:00", "2026-12-22T01:00:00+00:00")
    # six entries in the window: the old one is out, the future-stamped one is in
    assert report["totals"] == {"calls": 6, "decoded_bytes": 1_505_050, "wire_bytes": 302_550}
    assert report["by_dataset"] == [
        {"dataset": "eod_full", "calls": 4, "decoded_bytes": 1_500_050, "wire_bytes": 300_050},
        {"dataset": "profile", "calls": 2, "decoded_bytes": 5_000, "wire_bytes": 2_500},
    ]
    assert report["by_day"] == [  # UTC dates, whatever offset the line was written with
        {"date": "2026-12-19", "calls": 1, "decoded_bytes": 3_000, "wire_bytes": 1_500},
        {"date": "2026-12-20", "calls": 4, "decoded_bytes": 1_002_050, "wire_bytes": 201_050},
        {"date": "2026-12-22", "calls": 1, "decoded_bytes": 500_000, "wire_bytes": 100_000},
    ]
    assert report["by_job"] == [
        {"job_id": "eod_full@2026-12-20", "calls": 4, "decoded_bytes": 1_500_050, "wire_bytes": 300_050,
         "first_utc": "2026-12-20T08:00:00+00:00", "last_utc": "2026-12-22T01:00:00+00:00"},
        {"job_id": "profile@2026-12-19", "calls": 2, "decoded_bytes": 5_000, "wire_bytes": 2_500,
         "first_utc": "2026-12-19T23:59:59+00:00", "last_utc": "2026-12-20T00:00:00+00:00"},
    ]
    assert report["jobs_in_window"] == 2
    assert report["by_status"] == {"200": 4, "429": 1, "error": 1} and report["truncated"] == 1
    # the summary agrees with the totals the pre-flight uses
    trailing = _report_ledger(tmp_path / "again").trailing()
    assert (trailing.calls, trailing.decoded_bytes, trailing.wire_bytes) == (6, 1_505_050, 302_550)


def test_summary_ceiling_fractions(tmp_path):
    ledger = _report_ledger(tmp_path)
    assert ledger.summary(ceiling_bytes=2_000_000, allowance_bytes=4_000_000)["ceiling"] == {
        "window_days": 30, "decoded_bytes": 1_505_050,
        "ceiling_bytes": 2_000_000, "used_fraction": 1_505_050 / 2_000_000, "remaining_bytes": 494_950,
        "allowance_bytes": 4_000_000, "allowance_used_fraction": 1_505_050 / 4_000_000,
        "allowance_remaining_bytes": 2_494_950,
    }
    over = ledger.summary(ceiling_bytes=1_000_000)["ceiling"]  # past the ceiling: never a negative remainder
    assert (over["used_fraction"], over["remaining_bytes"]) == (1.50505, 0)
    assert (over["allowance_bytes"], over["allowance_used_fraction"], over["allowance_remaining_bytes"]) == (None, None, None)
    for bad in ({"ceiling_bytes": 0}, {"ceiling_bytes": 1, "allowance_bytes": 0}, {"ceiling_bytes": 1, "days": 0},
                {"ceiling_bytes": 1, "days": -3}, {"ceiling_bytes": 1, "top_jobs": 0}):
        with pytest.raises(ProviderConfigError):
            ledger.summary(**bad)


def test_summary_window_boundary_and_the_ceiling_keeps_its_own_window(tmp_path):
    ledger = _report_ledger(tmp_path, [
        _line((NOW - timedelta(days=7)).isoformat(), "profile", "a", 100, 10),  # exactly on the boundary: out
        _line((NOW - timedelta(days=7) + timedelta(seconds=1)).isoformat(), "profile", "b", 20, 2),
        _line(NOW.isoformat(), "profile", "c", 3, 1),
    ])
    week = ledger.summary(days=7, ceiling_bytes=1_000)
    assert week["window_start_utc"] == "2026-12-14T12:00:00+00:00" and week["window_days"] == 7
    assert week["totals"] == {"calls": 2, "decoded_bytes": 23, "wire_bytes": 3}
    assert [row["job_id"] for row in week["by_job"]] == ["b", "c"] and week["entries_in_ledger"] == 3
    # a short report does not shrink what counts against the ceiling: that is always the ledger's 30 days
    assert (week["ceiling"]["window_days"], week["ceiling"]["decoded_bytes"], week["ceiling"]["used_fraction"]) == (30, 123, 0.123)
    assert ledger.summary(days=7, ceiling_bytes=1_000, now=NOW + timedelta(seconds=1))["totals"]["calls"] == 1
    assert ledger.summary(days=8, ceiling_bytes=1_000)["totals"]["decoded_bytes"] == 123

    # nor does a long report inflate it
    long = _report_ledger(tmp_path / "long").summary(days=60, ceiling_bytes=2_000_000)
    assert long["totals"]["decoded_bytes"] == 6_505_050 and long["ceiling"]["decoded_bytes"] == 1_505_050
    day = _report_ledger(tmp_path / "day").summary(days=1, ceiling_bytes=2_000_000)
    assert day["totals"] == {"calls": 1, "decoded_bytes": 500_000, "wire_bytes": 100_000}  # only the future-stamped entry
    assert day["ceiling"]["decoded_bytes"] == 1_505_050


def test_summary_lists_only_the_ten_largest_jobs(tmp_path):
    lines = [_line(NOW.isoformat(), "profile", f"job-{i:02d}", 1_000 + (i % 6), 1) for i in range(12)]
    report = _report_ledger(tmp_path, lines).summary(ceiling_bytes=GB)
    assert report["jobs_in_window"] == 12 and len(report["by_job"]) == 10
    # largest first; equal sizes in job-id order, so the list is stable from run to run
    assert [row["job_id"] for row in report["by_job"]][:5] == ["job-05", "job-11", "job-04", "job-10", "job-03"]
    assert {row["job_id"] for row in report["by_job"]}.isdisjoint({"job-00", "job-06"})  # the two smallest
    assert report["totals"]["calls"] == 12  # jobs left out of the list are still in the totals


def test_summary_of_an_empty_or_missing_ledger_is_all_zeros(tmp_path):
    missing = _ledger(tmp_path / "missing")
    empty = _report_ledger(tmp_path / "empty", [])
    assert not missing.path.exists() and empty.path.read_bytes() == b""
    for ledger in (missing, empty):
        report = ledger.summary(ceiling_bytes=10 * MB, allowance_bytes=20 * MB)
        assert report["totals"] == {"calls": 0, "decoded_bytes": 0, "wire_bytes": 0}
        assert (report["entries_in_ledger"], report["first_entry_utc"], report["last_entry_utc"]) == (0, None, None)
        assert (report["by_dataset"], report["by_day"], report["by_job"], report["by_status"]) == ([], [], [], {})
        assert (report["truncated"], report["jobs_in_window"]) == (0, 0)
        assert (report["ceiling"]["used_fraction"], report["ceiling"]["remaining_bytes"]) == (0.0, 10 * MB)
        assert report["ceiling"]["allowance_remaining_bytes"] == 20 * MB
    assert not missing.path.exists()  # reporting on a missing ledger does not create it


def test_summary_fails_closed_on_a_malformed_or_unreadable_ledger(tmp_path):
    ledger = _report_ledger(tmp_path)
    with open(ledger.path, "a") as fh:
        fh.write('{"ts_utc": "2026-12-21T12:00:00+00:00", "wire_bytes": 1, "decod\n')  # torn final line
    with pytest.raises(LedgerError, match="line 8"):
        ledger.summary(ceiling_bytes=GB)
    unreadable = _ledger(tmp_path / "dir")
    unreadable.path.mkdir(parents=True)  # a directory where the ledger should be
    for read in (lambda: unreadable.summary(ceiling_bytes=GB), unreadable.trailing):
        with pytest.raises(LedgerError, match="cannot be read"):
            read()


def test_summary_counts_only_its_own_provider(tmp_path):
    other = json.dumps({"ts_utc": NOW.isoformat(), "provider": "other", "dataset": "x", "job_id": "x@1",
                        "status": 200, "wire_bytes": 9, "decoded_bytes": 900, "truncated": True})
    report = _report_ledger(tmp_path, [*_REPORT_LINES, other]).summary(ceiling_bytes=2_000_000)
    assert report["entries_in_ledger"] == 8 and report["totals"]["decoded_bytes"] == 1_505_050
    assert report["truncated"] == 1 and report["ceiling"]["decoded_bytes"] == 1_505_050
    assert report["last_entry_utc"] == "2026-12-22T01:00:00+00:00"


# ── the usage command ────────────────────────────────────────────────────────
@pytest.fixture
def usage_cli(tmp_path, monkeypatch):
    """Runs ``fmp_ingest.py usage`` on a temp ledger with no key anywhere and the network closed."""
    def refuse(*_a, **_k):
        raise AssertionError("the usage command must make no network call and read no key")

    monkeypatch.delenv(fmp.KEY_NAME, raising=False)
    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(fmp, "load_key", refuse)
    monkeypatch.setattr(fmp, "make_transport", refuse)

    def factory(**kw):
        adapter = fmp.FmpAdapter(env_path=tmp_path / "absent.env", **kw)  # no transport, no key anywhere
        adapter.ledger = UsageLedger(adapter.ledger.path, provider="fmp", clock=_Clock())  # a fixed "now"
        return adapter

    def run(ledger_path, *argv):
        return fmp_ingest.main(["usage", "--ledger", str(ledger_path), *argv], adapter_factory=factory)

    return run


def test_cli_usage_text_report(tmp_path, usage_cli, capsys):
    ledger = _report_ledger(tmp_path)
    before = ledger.path.read_bytes()
    assert usage_cli(ledger.path, "--ceiling-gb", "0.002") == 0
    out = capsys.readouterr().out
    for expected in (
        "Window         trailing 30 days: 2026-11-21T12:00:00+00:00 -> 2026-12-21T12:00:00+00:00 (UTC)",
        f"Ledger         {ledger.path}",
        "7 entries, first 2026-11-01T10:00:00+00:00, last 2026-12-22T01:00:00+00:00",
        "Totals         6 calls, 1.5 MB decoded, 302.6 KB on the wire",
        "Ceiling        75.25% of 2.0 MB used (1.5 MB decoded in the trailing 30 days), 494.9 KB remaining",
        "Allowance      0.00% of the published 150.00 GB, 150.00 GB remaining",
        "By dataset", "By day (UTC)", "Top jobs by decoded bytes (2 of 2)",
        "Responses      2 not 200 (429: 1, error: 1), 1 truncated, of 6 calls",
    ):
        assert expected in out, (expected, out)
    rows = {line.split()[0]: line.split()[1:] for line in out.splitlines() if line.startswith("  ")}
    assert rows["eod_full"] == ["4", "1.5", "MB", "300.1", "KB"] and rows["profile"] == ["2", "5.0", "KB", "2.5", "KB"]
    assert rows["2026-12-19"] == ["1", "3.0", "KB", "1.5", "KB"] and rows["2026-12-22"][0] == "1"
    assert rows["profile@2026-12-19"][-3:] == ["2026-12-19T23:59:59+00:00", "->", "2026-12-20T00:00:00+00:00"]
    assert out.index("  eod_full ") < out.index("  profile ")  # largest dataset first
    closing = out.rstrip().splitlines()[-1]
    for expected in ("OUR ledger", "decoded bytes", "no usage headers", "125 MB (2026-12-21)", "predates the ledger"):
        assert expected in closing, (expected, closing)
    assert ledger.path.read_bytes() == before  # the report changes nothing

    assert usage_cli(ledger.path, "--days", "1") == 0  # a shorter window, the default ceiling
    out = capsys.readouterr().out
    assert "Window         trailing 1 days: 2026-12-20T12:00:00+00:00" in out
    assert "Totals         1 calls, 500.0 KB decoded, 100.0 KB on the wire" in out
    assert "Ceiling        0.00% of 75.00 GB used (1.5 MB decoded in the trailing 30 days)" in out
    assert "Responses      0 not 200, 0 truncated, of 1 calls" in out
    assert ledger.path.read_bytes() == before


def test_cli_usage_json_report(tmp_path, usage_cli, capsys):
    ledger = _report_ledger(tmp_path)
    before = ledger.path.read_bytes()
    assert usage_cli(ledger.path, "--json", "--days", "45", "--ceiling-gb", "0.002") == 0
    out = capsys.readouterr().out
    report = json.loads(out)  # JSON and nothing else
    assert out == json.dumps(report, indent=2, sort_keys=True) + "\n"
    assert report == ledger.summary(days=45, ceiling_bytes=2_000_000, allowance_bytes=fmp.BANDWIDTH_ALLOWANCE_BYTES)
    assert report["window_days"] == 45 and report["totals"]["decoded_bytes"] == 1_505_050
    assert report["ceiling"]["used_fraction"] == pytest.approx(0.752525)
    assert report["ceiling"]["allowance_bytes"] == 150 * GB
    assert ledger.path.read_bytes() == before

    assert usage_cli(ledger.path, "--json") == 0  # the defaults: the ledger's 30 days, half the allowance
    report = json.loads(capsys.readouterr().out)
    assert (report["window_days"], report["ceiling"]["ceiling_bytes"]) == (30, fmp.DEFAULT_CEILING_BYTES)


def test_cli_usage_on_a_missing_ledger_reports_zeros_and_creates_nothing(tmp_path, usage_cli, capsys):
    path = tmp_path / "governance" / "absent.jsonl"
    assert usage_cli(path) == 0
    out = capsys.readouterr().out
    assert "0 entries, first -, last -" in out and "Totals         0 calls, 0.0 KB decoded, 0.0 KB on the wire" in out
    assert out.count("(none)") == 3 and "Responses      0 not 200, 0 truncated, of 0 calls" in out
    assert usage_cli(path, "--json") == 0
    assert json.loads(capsys.readouterr().out)["totals"] == {"calls": 0, "decoded_bytes": 0, "wire_bytes": 0}
    assert not path.exists() and not path.parent.exists()
    assert not (tmp_path / "absent.env").exists()


def test_cli_usage_refuses_a_malformed_ledger_and_bad_arguments(tmp_path, usage_cli, capsys):
    ledger = _report_ledger(tmp_path, [*_REPORT_LINES, "{not json"])
    before = ledger.path.read_bytes()
    for argv in ((), ("--json",)):
        assert usage_cli(ledger.path, *argv) == 1
        out = capsys.readouterr().out
        assert out.startswith("REFUSED: ") and "line 8 is malformed" in out and len(out.splitlines()) == 1
    assert ledger.path.read_bytes() == before  # refused, and still untouched
    (tmp_path / "is-a-directory").mkdir()
    assert usage_cli(tmp_path / "is-a-directory") == 1
    out = capsys.readouterr().out
    assert out.startswith("REFUSED: ") and "cannot be read" in out
    good = _report_ledger(tmp_path / "good")
    for days in ("0", "-5"):
        assert usage_cli(good.path, "--days", days) == 1
        assert "REFUSED: " in capsys.readouterr().out
