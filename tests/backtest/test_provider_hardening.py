"""Tests for the hardening added when the E12-S1 round was integrated (2026-12-22).

Each one closes a defect found by reading the pipeline end to end:
    * a gate report's hash must not change when a rerun lands nothing new
    * a refused key or plan (401/402/403) stops the job at the first refusal
    * a damaged checkpoint file is a clean stop, not a traceback
    * a trial pull holds the same lock as a real job and is told apart in the ledger
    * after a 429 or a refused key the command does not suggest rerunning
    * validate, promote and the instrument master stop with a list when a file they
      need is iCloud-evicted, and download only when the operator passed --hydrate

Offline — scripted transport, temp directories. Nothing here contacts FMP or reads a real key.

Run:  python -m pytest tests/backtest/test_provider_hardening.py -q
"""

from __future__ import annotations

import gzip
import json
from pathlib import Path
import sys

import pytest

_REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_REPO / "services"))
sys.path.insert(0, str(_REPO / "scripts" / "backtest"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from backtesting import eviction  # noqa: E402
from backtesting import instrument_master as im  # noqa: E402
from backtesting.providers import fmp  # noqa: E402
from backtesting.providers.ingest import LOCK_NAME, JobLocked, job_lock  # noqa: E402
from backtesting.providers.transport import RawResponse  # noqa: E402
import build_instrument_master  # noqa: E402
import fmp_ingest  # noqa: E402
from test_provider_promote import DAY, KEY, SYMBOLS, Env, _manifest  # noqa: E402


@pytest.fixture
def env(tmp_path) -> Env:
    return Env(tmp_path)


def _refusal(status: int) -> RawResponse:
    return RawResponse(status, {}, b'{"Error Message": "Invalid API KEY."}', 37, False, 0.0)


# ── the report hash ──────────────────────────────────────────────────────────
def test_rerun_that_lands_nothing_new_leaves_the_report_hash_unchanged(env):
    ingest_dir = env.fetch("profile_bulk", {})
    first = env.adapter().validate("profile_bulk", ingest_dir)
    lines_before = len(_manifest(ingest_dir))
    env.fetch("profile_bulk", {})  # replays the parts, re-sends only the end-of-list request
    assert len(_manifest(ingest_dir)) == lines_before + 1  # the manifest grew …
    again = env.adapter().validate("profile_bulk", ingest_dir)
    assert again["report_sha256"] == first["report_sha256"]  # … and an approval of the report still holds
    assert "manifest_lines" not in again["counts"]


# ── refused key or plan ──────────────────────────────────────────────────────
@pytest.mark.parametrize("status", [401, 402, 403])
def test_refused_key_or_plan_stops_the_job_at_the_first_refusal(env, status, capsys):
    for symbol in SYMBOLS:
        env.transport.fail[symbol] = [_refusal(status)]
    adapter = env.adapter()
    ingest_dir = adapter.ingest_dir("profile", DAY)
    result = adapter.fetch(adapter.plan("profile", {"sets": {"symbol": SYMBOLS}}), ingest_dir)
    assert env.transport.calls == 1 and result["requests_fetched"] == 1  # one request, not one per symbol
    # the interrupted scope item counts as not run, like every item after it
    assert f"HTTP {status}" in result["stop_reason"] and result["scopes_not_run"] == len(SYMBOLS)
    refused = _manifest(ingest_dir)[0]
    assert refused["status"] == status and "Invalid API KEY" in refused["error_excerpt"] and KEY not in json.dumps(refused)
    assert not (ingest_dir.parent.parent / LOCK_NAME).exists()  # the lock is released

    code = fmp_ingest.main(["fetch", "--dataset", "profile", "--symbols", "KO", "--yes",
                            "--ingest-date", DAY.isoformat()],
                           adapter_factory=lambda **kw: _refusing(env, status, **kw))
    out = capsys.readouterr().out
    assert code == 2 and "Fix the key or the plan first" in out and "To resume, rerun" not in out


def _refusing(env: Env, status: int, **kw):
    env.transport.fail["KO"] = [_refusal(status)]
    return env.adapter(**kw)


def test_a_rate_limit_stop_does_not_suggest_rerunning(env, capsys):
    env.transport.fail["AAPL"] = [RawResponse(429, {}, b"slow down", 9, False, 0.0)]
    code = fmp_ingest.main(["fetch", "--dataset", "profile", "--symbols", "AAPL,MSFT", "--yes",
                            "--ingest-date", DAY.isoformat()], adapter_factory=env.adapter)
    out = capsys.readouterr().out
    assert code == 2 and "do NOT rerun now" in out and "To resume, rerun" not in out
    assert env.transport.calls == 1


def test_an_ordinary_stop_still_says_how_to_resume(env, capsys):
    code = fmp_ingest.main(["fetch", "--dataset", "profile", "--symbols", ",".join(SYMBOLS), "--yes",
                            "--max-calls", "2", "--ingest-date", DAY.isoformat()], adapter_factory=env.adapter)
    assert code == 2 and "To resume, rerun the same command" in capsys.readouterr().out


# ── damaged checkpoint ───────────────────────────────────────────────────────
def test_damaged_checkpoint_is_a_clean_stop_and_the_file_is_left_in_place(env, capsys):
    ingest_dir = env.fetch("profile", {"symbol": SYMBOLS})
    victim = sorted((ingest_dir / "responses").glob("*.gz"))[0]
    victim.write_bytes(b"not gzip at all")
    calls = env.transport.calls
    code = fmp_ingest.main(["fetch", "--dataset", "profile", "--symbols", ",".join(SYMBOLS), "--yes",
                            "--ingest-date", DAY.isoformat()], adapter_factory=env.adapter)
    out = capsys.readouterr().out
    assert code == 2 and "cannot be read" in out and "Move it aside" in out and "Traceback" not in out
    assert victim.read_bytes() == b"not gzip at all" and env.transport.calls <= calls + len(SYMBOLS)


# ── trial pulls ──────────────────────────────────────────────────────────────
def test_trial_pull_holds_the_real_lock_and_is_told_apart_in_the_ledger(env, monkeypatch):
    monkeypatch.setattr(fmp, "DATA_ROOT", env.data)
    ledger = env.tmp / "usage.jsonl"
    trial = fmp.trial_adapter("E99-S9", ledger_path=ledger, transport=env.transport, secret_for_redaction=KEY,
                              pace_s=0.0, sleep=lambda _s: None)
    plan = trial.plan("profile", {"sets": {"symbol": ["AAPL"]}})
    real_lock = env.data / "quarantine" / "fmp" / LOCK_NAME
    with job_lock(real_lock, "a real job"):  # a real job is running: the trial must wait its turn
        with pytest.raises(JobLocked):
            trial.fetch(plan, trial.ingest_dir("profile", DAY))
    assert env.transport.calls == 0
    trial.fetch(plan, trial.ingest_dir("profile", DAY))
    assert not real_lock.exists()
    jobs = {json.loads(line)["job_id"] for line in ledger.read_text().splitlines()}
    assert jobs == {"trial:E99-S9:profile@2026-12-21"}
    env.adapter(ledger_path=ledger).fetch(env.adapter().plan("profile", {"sets": {"symbol": ["MSFT"]}}),
                                           env.adapter().ingest_dir("profile", DAY))
    jobs = {json.loads(line)["job_id"] for line in ledger.read_text().splitlines()}
    assert jobs == {"trial:E99-S9:profile@2026-12-21", "profile@2026-12-21"}


# ── iCloud eviction pre-flight ───────────────────────────────────────────────
@pytest.fixture
def evict(monkeypatch):
    """Make chosen paths look evicted; record any download attempt."""
    state = {"evicted": set(), "downloads": []}

    def find(paths, *, stat=None):
        return [Path(p) for p in dict.fromkeys(Path(p) for p in paths) if Path(p) in state["evicted"]]

    def run(argv, **_kwargs):
        state["downloads"].append(Path(argv[-1]))
        state["evicted"].discard(Path(argv[-1]))  # the download completes at once

    monkeypatch.setattr(eviction, "find_evicted", find)
    # ``require_local`` binds run/sleep/clock as defaults when it is defined, so patching the
    # subprocess module would not reach it. Replace the defaults themselves: no real brctl, no real wait.
    defaults = eviction.require_local.__kwdefaults__
    monkeypatch.setitem(defaults, "run", run)
    monkeypatch.setitem(defaults, "sleep", lambda _s: None)
    monkeypatch.setitem(defaults, "timeout_s", 0.0)
    monkeypatch.setattr(eviction, "_downloads_allowed", False)
    return state


def test_validate_stops_with_the_list_when_a_response_is_evicted(env, evict, capsys):
    ingest_dir = env.fetch("profile", {"symbol": SYMBOLS})
    files = sorted((ingest_dir / "responses").glob("*.gz"))
    evict["evicted"].update(files[:2])
    with pytest.raises(eviction.EvictedFilesError) as err:
        env.adapter().validate("profile", ingest_dir)
    assert err.value.paths == files[:2] and "--hydrate" in str(err.value)
    assert not (ingest_dir / "_gate_report.json").exists() and evict["downloads"] == []

    run = lambda *argv: fmp_ingest.main(list(argv), adapter_factory=env.adapter)  # noqa: E731
    assert run("validate", "--dataset", "profile") == 1
    out = capsys.readouterr().out
    assert "REFUSED: 2 of 4 file(s) are iCloud-evicted" in out and files[0].name in out
    assert run("validate", "--dataset", "profile", "--hydrate") == 0  # the operator asked: download exactly those
    assert evict["downloads"] == files[:2] and "Verdict        PASS" in capsys.readouterr().out
    assert eviction.downloads_allowed() is False  # --hydrate ends with the command that was given it


def test_promote_and_snapshot_stop_when_a_build_or_report_is_evicted(env, evict):
    pytest.importorskip("pyarrow")
    pytest.importorskip("qe.data.snapshot")
    ingest_dir, report = env.validated()
    env.approve(report)
    evict["evicted"].add(ingest_dir / "_gate_report.json")
    with pytest.raises(eviction.EvictedFilesError):
        env.adapter().promote("profile", ingest_dir)
    assert not (env.data / "lake").exists()
    evict["evicted"].clear()
    build = env.adapter().promote("profile", ingest_dir)
    evict["evicted"].add(Path(build["build_dir"]) / "part-0.parquet")
    with pytest.raises(eviction.EvictedFilesError):
        env.adapter().snapshot("profile")
    with pytest.raises(eviction.EvictedFilesError):
        env.adapter().promote("profile", ingest_dir)  # checking the existing build would hash that file
    assert not (env.data / "lake" / "_snapshots").exists() and evict["downloads"] == []


def test_instrument_master_stops_when_an_input_file_is_evicted(tmp_path, evict, capsys):
    data = tmp_path / "data"
    master = data / im.NSE_MASTER_REL
    master.parent.mkdir(parents=True)
    master.write_text("SYMBOL,NAME OF COMPANY, SERIES, DATE OF LISTING, PAID UP VALUE, MARKET LOT, ISIN NUMBER, FACE VALUE\n"
                      "INFY,Infosys Limited,EQ,08-FEB-1995,5,1,INE009A01021,5\n")
    folder = data / "lake" / "ohlcv" / "market=NSE" / "segment=EQ" / "symbol=INFY" / "interval=1d" / "year=2026"
    folder.mkdir(parents=True)
    (data / "lake_v2" / "nse-cal-v1" / "ohlcv").mkdir(parents=True)
    evict["evicted"].add(master)
    with pytest.raises(eviction.EvictedFilesError):
        im.plan(data)
    assert build_instrument_master.main(["report", "--data-root", str(data)]) == 1
    assert "REFUSED: 1 of 2 file(s) are iCloud-evicted" in capsys.readouterr().out
    assert build_instrument_master.main(["report", "--data-root", str(data), "--hydrate"]) == 0
    assert evict["downloads"] == [master]


# ── findings of the independent review (2026-12-22) ──────────────────────────
@pytest.mark.parametrize("status", [200, 401])
def test_an_echoed_key_reaches_neither_the_terminal_nor_the_manifest(env, status, capsys):
    """A 200 error body was printed unscrubbed; a key cut by the 200-byte excerpt left a prefix behind."""
    padding = "x" * (200 - len("Invalid API KEY ") - 20)  # puts the key across the excerpt's 200-byte cut
    body = json.dumps({"Error Message": f"{padding} Invalid API KEY {KEY} for this request"}).encode()
    env.transport.fail["AAPL"] = [RawResponse(status, {}, body, len(body), False, 0.0)]
    code = fmp_ingest.main(["fetch", "--dataset", "profile", "--symbols", "AAPL", "--yes",
                            "--ingest-date", DAY.isoformat()], adapter_factory=env.adapter)
    out = capsys.readouterr().out
    assert code == 2
    for leak in (KEY, KEY[:11]):
        assert leak not in out, "credential on the terminal"
        for path in (p for p in env.data.rglob("*") if p.is_file()):
            data = path.read_bytes()
            assert leak.encode() not in (gzip.decompress(data) if path.suffix == ".gz" else data), path
    ingest_dir = env.adapter().ingest_dir("profile", DAY)
    line = _manifest(ingest_dir)[0]
    assert line["key_echoed_and_scrubbed"] is True  # scrubbed before the excerpt was cut, so no prefix survives


def _corrupt_deflate(path: Path) -> None:
    """Keep a valid gzip header but damage the compressed stream (raises zlib.error, not BadGzipFile)."""
    data = bytearray(path.read_bytes())
    for i in range(12, min(len(data) - 8, 40)):
        data[i] ^= 0xFF
    path.write_bytes(bytes(data))


def test_a_damaged_stream_inside_a_valid_gzip_header_is_a_clean_stop_and_a_failed_gate(env, capsys):
    ingest_dir = env.fetch("profile", {"symbol": SYMBOLS})
    victim = sorted((ingest_dir / "responses").glob("*.gz"))[0]
    _corrupt_deflate(victim)
    code = fmp_ingest.main(["fetch", "--dataset", "profile", "--symbols", ",".join(SYMBOLS), "--yes",
                            "--ingest-date", DAY.isoformat()], adapter_factory=env.adapter)
    assert code == 2 and "cannot be read (error)" in capsys.readouterr().out
    report = env.adapter().validate("profile", ingest_dir)
    assert report["verdict"] == "FAIL"
    assert any(f["check"] == "integrity" and "corrupt" in f["message"] for f in report["findings"])


def test_fetch_resume_stops_with_the_list_when_a_stored_response_is_evicted(env, evict, capsys):
    ingest_dir = env.fetch("profile", {"symbol": SYMBOLS})
    victim = sorted((ingest_dir / "responses").glob("*.gz"))[0]
    evict["evicted"].add(victim)
    summary_before = (ingest_dir / "_summary.json").read_bytes()
    calls = env.transport.calls
    argv = ["fetch", "--dataset", "profile", "--symbols", ",".join(SYMBOLS), "--yes", "--ingest-date", DAY.isoformat()]
    assert fmp_ingest.main(argv, adapter_factory=env.adapter) == 1
    assert "REFUSED: 1 of 5 file(s) are iCloud-evicted" in capsys.readouterr().out
    assert env.transport.calls == calls and (ingest_dir / "_summary.json").read_bytes() == summary_before
    assert not (ingest_dir.parent.parent / LOCK_NAME).exists()
    assert fmp_ingest.main([*argv, "--hydrate"], adapter_factory=env.adapter) == 0
    assert evict["downloads"] == [victim] and env.transport.calls == calls  # downloaded, then replayed: nothing sent
