"""Tests for the resumable ingest job and the operator command (ADR-048, story E09-S4).

Acceptance (docs/fmp/14-implementation-roadmap.md §4):
    * a job killed midway and rerun makes no duplicate request
    * (the live 20-call smoke run is an operator-approved step, not a test)

Also: `plan` makes no network call and reads no key; lock contention; failures are
not checkpointed; a crash between the response file and its manifest line; a 429
stops the job; the credential never reaches disk. Offline — scripted transport,
temp directories. Nothing here contacts FMP or reads a real key.

Run:  python -m pytest tests/backtest/test_provider_ingest.py -q
"""

from __future__ import annotations

from datetime import date, timedelta
import gzip
import hashlib
import json
import os
from pathlib import Path
import sys

import pytest

_REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_REPO / "services"))
sys.path.insert(0, str(_REPO / "scripts" / "backtest"))

from backtesting.providers import fmp  # noqa: E402
from backtesting.providers.base import ProviderConfigError  # noqa: E402
from backtesting.providers.catalog import CatalogError  # noqa: E402
from backtesting.providers.ingest import (  # noqa: E402
    LOCK_NAME,
    JobLocked,
    count_checkpoints,
    expand_scopes,
    job_lock,
    make_plan,
)
from backtesting.providers.transport import RawResponse  # noqa: E402
from backtesting.providers.usage import MB, BudgetExceeded  # noqa: E402
import fmp_ingest  # noqa: E402

KEY = "INGEST-TEST-KEY-0123456789"
DAY = date(2026, 12, 21)
SYMBOLS = ["AAPL", "MSFT", "JPM", "IBM", "META", "SPY"]
BARS = [date(1990, 1, 1) + timedelta(days=i) for i in range(12_000)]  # ends 2022-11-08


class FakeFmp:
    """A scripted FMP: answers by path, records every request, can be told to fail."""

    def __init__(self):
        self.calls: list[tuple[str, tuple]] = []
        self.fail: dict[str, list[RawResponse]] = {}  # symbol -> responses to serve first
        self.auth = "header"

    def get(self, path, params, cap):
        self.calls.append((path, tuple(sorted(params.items()))))
        symbol = params.get("symbol", "")
        if self.fail.get(symbol):
            return self.fail[symbol].pop(0)
        if path == "profile":
            body = json.dumps([{"symbol": symbol, "isin": f"US{symbol}", "exchange": "NASDAQ", "currency": "USD"}])
        elif path == "splits":
            body = "[]" if symbol == "SPY" else json.dumps([{"symbol": symbol, "date": "2020-08-31", "numerator": 4, "denominator": 1}])
        elif path == "historical-price-eod/full":
            lo, hi = date.fromisoformat(params["from"]), date.fromisoformat(params["to"])
            rows = sorted((d for d in BARS if lo <= d <= hi), reverse=True)[:5000]
            body = json.dumps([{"symbol": symbol, "date": d.isoformat(), "close": 1.0} for d in rows])
        else:
            body = "[]"
        raw = body.encode()
        truncated = len(raw) > cap
        return RawResponse(200, {}, raw[:cap], len(raw) // 5, truncated, 0.0)

    def duplicates(self):
        return sorted({c for c in self.calls if self.calls.count(c) > 1})


def _ok(obj) -> RawResponse:
    raw = json.dumps(obj).encode()
    return RawResponse(200, {}, raw, len(raw), False, 0.0)


@pytest.fixture
def env(tmp_path):
    transport = FakeFmp()

    def adapter(**kw):
        return fmp.FmpAdapter(
            landing_root=tmp_path / "quarantine" / "fmp", ledger_path=tmp_path / "governance" / "usage.jsonl",
            transport=transport, secret_for_redaction=KEY, pace_s=0.0, sleep=lambda _s: None, **kw,
        )

    return transport, adapter, tmp_path


def _run(adapter, dataset, sets, **scope):
    plan = adapter.plan(dataset, {"sets": sets, **scope})
    return plan, adapter.fetch(plan, adapter.ingest_dir(dataset, DAY))


def _manifest(ingest_dir: Path) -> list[dict]:
    return [json.loads(line) for line in (ingest_dir / "_manifest.jsonl").read_text().splitlines()]


# ── planning ─────────────────────────────────────────────────────────────────
def test_plan_makes_no_network_call_and_reads_no_key(tmp_path, monkeypatch):
    monkeypatch.delenv(fmp.KEY_NAME, raising=False)
    adapter = fmp.FmpAdapter(landing_root=tmp_path / "q", ledger_path=tmp_path / "l.jsonl",
                             env_path=tmp_path / "absent.env")  # no transport, no key anywhere
    plan = adapter.plan("eod_full", {"sets": {"symbol": ["AAPL", "MSFT"]}})
    assert (plan.est_calls, plan.est_decoded_bytes) == (6, 6 * 1_080_000)  # 2 symbols x 3 windows
    assert (plan.max_calls, plan.max_decoded_bytes) == (10, 9_720_000)  # 1.5 x, floor of 10 calls
    assert any("paged" in n for n in plan.notes) and not (tmp_path / "q").exists()
    with pytest.raises(ProviderConfigError, match=fmp.KEY_NAME):  # only a fetch needs the key
        adapter.fetch(plan, adapter.ingest_dir("eod_full", DAY))
    assert not (tmp_path / "q" / LOCK_NAME).exists()  # the lock is released on that failure


def test_scope_expansion_and_plan_rules():
    catalog = fmp.load_fmp_catalog()
    stmt = catalog["income_statement"]
    items = expand_scopes(stmt, {"symbol": ["AAPL", "MSFT", "AAPL"], "period": ["annual", "quarter"]})
    assert items == [{"symbol": "AAPL", "period": "annual"}, {"symbol": "AAPL", "period": "quarter"},
                     {"symbol": "MSFT", "period": "annual"}, {"symbol": "MSFT", "period": "quarter"}]
    assert expand_scopes(catalog["eod_full"], {"symbol": ["X"], "from": ["2020-01-01"]}) == [{"symbol": "X", "from": "2020-01-01"}]
    assert expand_scopes(catalog["stock_list"], {}) == [{}]
    for dataset, sets in (("income_statement", {"symbol": ["AAPL"]}),  # period missing
                          ("profile", {"symbol": ["AAPL"], "from": ["2020-01-01"]}),  # from not allowed here
                          ("profile", {"symbol": []}), ("profile", {"symbol": ["AAPL", ""]}),
                          ("profile", {"ticker": ["AAPL"]})):
        with pytest.raises(CatalogError):
            expand_scopes(catalog[dataset], sets)
    plan = make_plan(catalog["profile"], [{"symbol": s} for s in SYMBOLS], max_calls=7, max_decoded_bytes=5000)
    assert (plan.est_calls, plan.est_decoded_bytes, plan.max_calls, plan.max_decoded_bytes) == (6, 18_600, 7, 5000)
    with pytest.raises(CatalogError):
        make_plan(catalog["profile"], [])
    with pytest.raises(CatalogError):
        make_plan(catalog["profile"], [{"ticker": "AAPL"}])
    with pytest.raises(CatalogError):
        fmp.FmpAdapter().plan("no_such_dataset", {"sets": {}})


# ── a complete run ───────────────────────────────────────────────────────────
def test_fetch_lands_responses_manifest_and_ledger(env):
    transport, make, tmp = env
    adapter = make()
    _, result = _run(adapter, "profile", {"symbol": SYMBOLS})
    ingest_dir = tmp / "quarantine" / "fmp" / "dataset=profile" / "ingest_date=2026-12-21"

    assert result["ok"] and result["requests_fetched"] == 6 and result["requests_replayed"] == 0
    assert (result["scopes_complete"], result["scopes_incomplete"], result["scopes_not_run"]) == (6, [], 0)
    records = _manifest(ingest_dir)
    assert len(records) == 6 == count_checkpoints(ingest_dir) == len(transport.calls)
    for rec in records:
        stored = gzip.decompress((ingest_dir / rec["body_file"]).read_bytes())
        assert hashlib.sha256(stored).hexdigest() == rec["sha256"] and len(stored) == rec["decoded_bytes"]
        assert json.loads(stored)[0]["symbol"] == rec["params"]["symbol"]  # body kept verbatim
        assert rec["status"] == 200 and rec["rows"] == 1 and rec["problem"] is None and not rec["recovered"]
        assert "apikey" not in rec["params"]
    # ledger totals equal the manifest (E09-S3's rule, now through the real job)
    trailing = adapter.ledger.trailing()
    assert trailing.calls == 6 and trailing.decoded_bytes == sum(r["decoded_bytes"] for r in records)
    assert result["budget_used"]["decoded_bytes"] == result["decoded_bytes_fetched"] == trailing.decoded_bytes
    assert not (tmp / "quarantine" / "fmp" / LOCK_NAME).exists()
    assert json.loads((ingest_dir / "_summary.json").read_text())["requests_fetched"] == 6
    # everything written sits under the landing root or the ledger path — nowhere else
    written = sorted(p.relative_to(tmp).parts[0] for p in tmp.rglob("*") if p.is_file())
    assert set(written) == {"quarantine", "governance"}


def test_empty_responses_are_complete_but_counted_as_empty(env):
    _, make, _ = env
    _, result = _run(make(), "splits", {"symbol": ["AAPL", "SPY"]})
    assert result["ok"] and result["scopes_complete"] == 2 and result["scopes_empty"] == 1 and result["rows"] == 1


# ── acceptance: resume makes no duplicate request ────────────────────────────
def test_acceptance_job_stopped_midway_resumes_without_duplicate_requests(env):
    transport, make, _ = env
    adapter = make()
    _, first = _run(adapter, "profile", {"symbol": SYMBOLS}, max_calls=4)  # the cap "kills" the job
    assert not first["ok"] and "call budget reached" in first["stop_reason"]
    assert (first["requests_fetched"], first["scopes_complete"], first["scopes_not_run"]) == (4, 4, 2)

    _, second = _run(adapter, "profile", {"symbol": SYMBOLS})  # rerun the same command
    assert second["ok"] and (second["requests_fetched"], second["requests_replayed"]) == (2, 4)
    assert len(transport.calls) == 6 and transport.duplicates() == []  # 6 symbols, 6 requests, none twice

    _, third = _run(adapter, "profile", {"symbol": SYMBOLS})  # a rerun of a finished job sends nothing
    assert third["ok"] and (third["requests_fetched"], third["requests_replayed"]) == (0, 6)
    assert len(transport.calls) == 6
    ingest_dir = adapter.ingest_dir("profile", DAY)
    assert len((ingest_dir / "_runs.jsonl").read_text().splitlines()) == 3  # every run is on record
    assert adapter.ledger.trailing().calls == 6  # replays cost no bandwidth and are not metered


def test_paged_job_stopped_between_pages_resumes_at_the_right_window(env):
    transport, make, _ = env
    adapter = make()
    sets = {"symbol": ["AAPL"], "to": ["2022-11-08"]}
    _, first = _run(adapter, "eod_full", sets, max_calls=2, max_decoded_bytes=50 * MB)
    assert not first["ok"] and first["requests_fetched"] == 2  # needs three windows

    _, second = _run(adapter, "eod_full", sets, max_decoded_bytes=50 * MB)
    assert second["ok"] and (second["requests_fetched"], second["requests_replayed"]) == (1, 2)
    assert second["rows"] == 12_000 and len(transport.calls) == 3 and transport.duplicates() == []
    windows = [dict(params)["to"] for _, params in transport.calls]
    assert windows[0] == "2022-11-08" and windows == sorted(windows, reverse=True)  # walked backwards once


def test_date_window_upper_bound_is_pinned_to_the_ingest_date_not_to_today(env):
    transport, make, _ = env
    adapter = make()
    _run(adapter, "eod_full", {"symbol": ["AAPL"]}, max_decoded_bytes=50 * MB)
    assert dict(transport.calls[0][1])["to"] == DAY.isoformat()  # so a resume on a later day re-derives the same request


# ── what is, and is not, a checkpoint ────────────────────────────────────────
def test_failures_are_recorded_but_not_checkpointed_and_are_retried_on_rerun(env):
    transport, make, _ = env
    adapter = make()
    transport.fail["MSFT"] = [RawResponse(500, {}, b"oops", 4, False, 0.0)] * 3
    transport.fail["JPM"] = [_ok({"Error Message": "Limit Reach"})]
    _, first = _run(adapter, "profile", {"symbol": ["AAPL", "MSFT", "JPM"]})
    assert not first["ok"] and first["stop_reason"] is None
    reasons = {i["scope"]["symbol"]: i["reason"] for i in first["scopes_incomplete"]}
    assert reasons == {"MSFT": "http_500", "JPM": "error_body: Limit Reach"}
    ingest_dir = adapter.ingest_dir("profile", DAY)
    assert count_checkpoints(ingest_dir) == 1  # only AAPL
    failed = [r for r in _manifest(ingest_dir) if r["problem"]]
    assert [(r["params"]["symbol"], r["attempts"], r["body_file"]) for r in failed] == [("MSFT", 3, None), ("JPM", 1, None)]

    _, second = _run(adapter, "profile", {"symbol": ["AAPL", "MSFT", "JPM"]})
    assert second["ok"] and (second["requests_fetched"], second["requests_replayed"]) == (2, 1)
    assert adapter.ledger.trailing().calls == 1 + 3 + 1 + 2  # every attempt that was sent is metered


def test_crash_between_response_file_and_manifest_line_does_not_refetch(env):
    transport, make, _ = env
    adapter = make()
    _run(adapter, "profile", {"symbol": ["AAPL", "MSFT"]})
    ingest_dir = adapter.ingest_dir("profile", DAY)
    lines = (ingest_dir / "_manifest.jsonl").read_text().splitlines()
    (ingest_dir / "_manifest.jsonl").write_text(lines[0] + "\n" + lines[1][: len(lines[1]) // 2])  # torn last line

    _, result = _run(adapter, "profile", {"symbol": ["AAPL", "MSFT"]})
    assert result["ok"] and result["requests_fetched"] == 0 and len(transport.calls) == 2
    after = (ingest_dir / "_manifest.jsonl").read_text().splitlines()
    assert after[0] == lines[0] and after[1] == lines[1][: len(lines[1]) // 2]  # earlier bytes untouched
    recovered = [json.loads(ln) for ln in after[2:]]  # the new record is on its own line, not glued on
    assert [(r["params"]["symbol"], r["recovered"], r["attempts"]) for r in recovered] == [("MSFT", True, 0)]


def test_a_429_stops_the_job_is_recorded_and_releases_the_lock(env):
    transport, make, tmp = env
    adapter = make()
    transport.fail["MSFT"] = [RawResponse(429, {}, b"{}", 2, False, 0.0)]
    _, result = _run(adapter, "profile", {"symbol": ["AAPL", "MSFT", "JPM"]})
    assert not result["ok"] and "429" in result["stop_reason"]
    assert (result["requests_fetched"], result["scopes_complete"], result["scopes_not_run"]) == (2, 1, 2)
    assert len(transport.calls) == 2  # JPM was never requested
    assert _manifest(adapter.ingest_dir("profile", DAY))[-1]["status"] == 429
    assert not (tmp / "quarantine" / "fmp" / LOCK_NAME).exists()


def test_byte_cap_truncation_is_not_checkpointed(env):
    _, make, _ = env
    adapter = make()
    _, result = _run(adapter, "eod_full", {"symbol": ["AAPL"], "to": ["2022-11-08"]}, max_decoded_bytes=1000)
    assert not result["ok"] and count_checkpoints(adapter.ingest_dir("eod_full", DAY)) == 0
    assert result["scopes_incomplete"][0]["reason"] == "truncated_at_byte_cap"


# ── credential hygiene ───────────────────────────────────────────────────────
def test_credential_never_reaches_disk_even_when_the_server_echoes_it(env):
    transport, make, tmp = env
    adapter = make()
    # A 404, not a 401: since 2026-12-22 a refused key (401/402/403) stops the whole job, which
    # test_provider_hardening.py covers. Here the error text must still be scrubbed of the key.
    transport.fail["MSFT"] = [RawResponse(404, {}, json.dumps({"Error Message": f"Invalid API KEY {KEY}"}).encode(), 9, False, 0.0)]
    transport.fail["JPM"] = [_ok({"Error Message": f"bad key {KEY}"})]
    transport.fail["IBM"] = [_ok([{"symbol": "IBM", "note": f"echo {KEY}"}])]  # echoed inside an accepted body
    _, result = _run(adapter, "profile", {"symbol": ["AAPL", "MSFT", "JPM", "IBM"]})
    assert result["scopes_complete"] == 2
    ingest_dir = adapter.ingest_dir("profile", DAY)
    for path in [p for p in tmp.rglob("*") if p.is_file()]:
        data = path.read_bytes()
        assert KEY.encode() not in data, path
        if path.suffix == ".gz":
            assert KEY.encode() not in gzip.decompress(data), path
    msft = next(r for r in _manifest(ingest_dir) if r["params"]["symbol"] == "MSFT")
    assert msft["error_excerpt"] and "<REDACTED>" in msft["error_excerpt"]  # the refusal text is kept, scrubbed
    ibm = next(r for r in _manifest(ingest_dir) if r["params"]["symbol"] == "IBM")
    assert ibm["key_echoed_and_scrubbed"] and b"<REDACTED>" in gzip.decompress((ingest_dir / ibm["body_file"]).read_bytes())


# ── lock ─────────────────────────────────────────────────────────────────────
def test_lock_contention_refuses_the_second_job_and_sends_nothing(env):
    transport, make, tmp = env
    adapter = make()
    lock = tmp / "quarantine" / "fmp" / LOCK_NAME
    with job_lock(lock, "other-job@2026-12-21"):
        with pytest.raises(JobLocked) as err:
            _run(adapter, "profile", {"symbol": ["AAPL"]})
        assert "other-job@2026-12-21" in str(err.value) and f"pid {os.getpid()}" in str(err.value)
        assert "running" in str(err.value) and "Nothing was sent" in str(err.value)
        assert transport.calls == [] and lock.exists()
    assert not lock.exists()
    _, result = _run(adapter, "profile", {"symbol": ["AAPL"]})  # free again
    assert result["ok"]


def test_stale_lock_is_reported_as_stale_and_lock_is_released_on_error(tmp_path):
    lock = tmp_path / LOCK_NAME
    lock.write_text(json.dumps({"pid": 2**31 - 2, "job_id": "dead@2026-01-01"}))
    with pytest.raises(JobLocked, match="NOT running \\(stale lock\\)"):
        with job_lock(lock, "new"):
            pass
    assert lock.exists()  # never removed automatically: the operator decides
    lock.unlink()
    with pytest.raises(RuntimeError):
        with job_lock(lock, "new"):
            raise RuntimeError("boom")
    assert not lock.exists()


# ── pre-flight and directory rules ───────────────────────────────────────────
def test_preflight_refuses_before_the_lock_and_before_any_request(env):
    transport, make, tmp = env
    adapter = make(ceiling_bytes=10_000)
    plan = adapter.plan("profile", {"sets": {"symbol": SYMBOLS}})  # estimate 18.6 KB > 10 KB ceiling
    with pytest.raises(BudgetExceeded, match="refusing to start"):
        adapter.fetch(plan, adapter.ingest_dir("profile", DAY))
    assert transport.calls == [] and not (tmp / "quarantine").exists()


def test_fetch_refuses_a_directory_that_is_not_this_datasets_ingest_dir(env):
    _, make, tmp = env
    adapter = make()
    plan = adapter.plan("profile", {"sets": {"symbol": ["AAPL"]}})
    for bad in (tmp / "somewhere", adapter.ingest_dir("splits", DAY), tmp / "dataset=profile" / "ingest_date=yesterday"):
        with pytest.raises(ProviderConfigError):
            adapter.fetch(plan, bad)


# ── operator command ─────────────────────────────────────────────────────────
def _cli(env, *argv):
    transport, _make, tmp = env
    base = ["--landing-root", str(tmp / "quarantine" / "fmp"), "--ledger", str(tmp / "governance" / "usage.jsonl")]

    def factory(**kw):
        return fmp.FmpAdapter(transport=transport, secret_for_redaction=KEY, pace_s=0.0, sleep=lambda _s: None, **kw)

    return fmp_ingest.main([argv[0], *base, *argv[1:]] if argv[0] != "datasets" else list(argv), adapter_factory=factory)


def test_cli_plan_then_fetch(env, capsys):
    transport, _, tmp = env
    assert _cli(env, "datasets") == 0 and "eod_full" in capsys.readouterr().out
    args = ("--dataset", "profile", "--symbols", ",".join(SYMBOLS), "--ingest-date", "2026-12-21")

    assert _cli(env, "plan", *args) == 0
    out = capsys.readouterr().out
    assert "PLAN ONLY" in out and "6 calls" in out and "[ESTIMATE]" in out and transport.calls == []
    assert not (tmp / "quarantine").exists()

    assert _cli(env, "fetch", *args) == 1  # no --yes: nothing happens
    assert "add --yes" in capsys.readouterr().out and transport.calls == []

    assert _cli(env, "fetch", *args, "--yes") == 0
    out = capsys.readouterr().out
    assert "6 sent, 0 replayed" in out and "Plan accuracy" in out and KEY not in out

    assert _cli(env, "fetch", *args, "--yes") == 0  # rerun: all from disk
    assert "0 sent, 6 replayed" in capsys.readouterr().out and len(transport.calls) == 6


def test_cli_exit_codes_and_scope_arguments(env, capsys, tmp_path):
    transport, _, _ = env
    symbols = tmp_path / "symbols.txt"
    symbols.write_text("# universe\nAAPL\n\nMSFT\n")
    common = ("--ingest-date", "2026-12-21")
    assert _cli(env, "plan", "--dataset", "income_statement", "--symbols-file", str(symbols),
                "--set", "period=annual,quarter", *common) == 0
    assert "Scope items    4" in capsys.readouterr().out
    assert _cli(env, "plan", "--dataset", "income_statement", "--symbols", "AAPL", *common) == 1  # period missing
    assert "REFUSED" in capsys.readouterr().out
    assert _cli(env, "plan", "--dataset", "nope", "--symbols", "AAPL", *common) == 1
    assert _cli(env, "plan", "--dataset", "profile", "--symbols", "AAPL", "--ceiling-gb", "0.000001", *common) == 1
    capsys.readouterr()
    assert _cli(env, "fetch", "--dataset", "profile", "--symbols", ",".join(SYMBOLS), "--max-calls", "2", "--yes", *common) == 2
    out = capsys.readouterr().out
    assert "STOPPED" in out and "To resume, rerun the same command" in out and len(transport.calls) == 2


def test_cli_defaults_point_at_quarantine_and_the_governance_ledger():
    adapter = fmp.FmpAdapter()
    assert adapter.landing_root == _REPO / "backtest-data" / "quarantine" / "fmp"
    assert adapter.ledger.path == _REPO / "governance" / "providers" / "fmp-usage.jsonl"
    assert adapter.ingest_dir("profile", DAY).relative_to(_REPO).parts[:3] == ("backtest-data", "quarantine", "fmp")


# ── verification pulls (story E05-S1) ────────────────────────────────────────
TRIAL_CATALOG = '''schema_version = 1
provider = "fmp"
[datasets.t_hypothesis]
path = "symbol-change"
markets = ["GLOBAL"]
params = { limit = 20000 }
est_bytes = 1000
[datasets.profile]
path = "profile"
markets = ["US"]
scope = ["symbol"]
required_fields = ["symbol", "isin"]
est_bytes = 100
'''


def test_trial_pull_lands_apart_from_real_ingests_and_can_never_be_promoted(env, monkeypatch):
    transport, _, tmp_path = env
    monkeypatch.setattr(fmp, "DATA_ROOT", tmp_path / "data")
    catalog = tmp_path / "trials.toml"
    catalog.write_text(TRIAL_CATALOG)
    trial = fmp.trial_adapter("E99-S9", catalog_path=catalog, ledger_path=tmp_path / "usage.jsonl",
                              transport=transport, secret_for_redaction=KEY, pace_s=0.0, sleep=lambda _s: None)
    assert sorted(trial.catalog()) == ["profile", "t_hypothesis"]  # its own catalog of hypotheses
    ingest_dir = trial.ingest_dir("profile", DAY)
    assert ingest_dir == tmp_path / "data" / "quarantine" / "fmp-trials" / "E99-S9" / "dataset=profile" / "ingest_date=2026-12-21"
    result = trial.fetch(trial.plan("profile", {"sets": {"symbol": ["AAPL", "MSFT"]}}), ingest_dir)
    assert result["ok"] and result["requests_fetched"] == 2
    real_landing = tmp_path / "data" / "quarantine" / "fmp"  # it holds the shared lock, and nothing else
    assert not real_landing.exists() or list(real_landing.iterdir()) == []
    assert len((tmp_path / "usage.jsonl").read_text().splitlines()) == 2  # still metered
    report = trial.validate("profile", ingest_dir)
    assert report["ingest"] == "quarantine/fmp-trials/E99-S9/dataset=profile/ingest_date=2026-12-21"
    with pytest.raises(ProviderConfigError, match="data_root and registry_path"):
        trial.promote("profile", ingest_dir)
    for bad in ("", "../escape", "a/b", ".hidden"):
        with pytest.raises(ProviderConfigError, match="trial name"):
            fmp.trial_adapter(bad)


def test_cli_trial_flags(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(fmp, "DATA_ROOT", tmp_path / "data")
    catalog = tmp_path / "trials.toml"
    catalog.write_text(TRIAL_CATALOG)
    ledger = ["--ledger", str(tmp_path / "usage.jsonl")]
    assert fmp_ingest.main(["plan", "--dataset", "t_hypothesis", "--catalog", str(catalog), *ledger]) == 1
    assert "only with --trial" in capsys.readouterr().out
    assert fmp_ingest.main(["plan", "--dataset", "t_hypothesis", "--trial", "E99-S9", "--catalog", str(catalog), *ledger]) == 0
    out = capsys.readouterr().out
    assert "TRIAL          E99-S9" in out and "quarantine/fmp-trials/E99-S9/dataset=t_hypothesis" in out
    assert fmp_ingest.main(["plan", "--dataset", "t_hypothesis", "--trial", "E99-S9", *ledger]) == 1  # not in the real catalog
    assert fmp_ingest.main(["plan", "--dataset", "profile", "--symbols", "AAPL", "--trial", "E99-S9",
                            "--landing-root", str(tmp_path / "x"), *ledger]) == 1
    assert not (tmp_path / "data").exists() and not (tmp_path / "usage.jsonl").exists()  # plan writes nothing
