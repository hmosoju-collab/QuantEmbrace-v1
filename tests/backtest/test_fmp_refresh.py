"""Tests for the FMP refresh policy and ``fmp_ingest.py refresh-plan`` (story E14-S1).

Offline: a fake landing tree in a temp directory, an adapter whose transport fails if called.
Nothing here contacts FMP, reads a key, or touches backtest-data/.

Run:  python -m pytest tests/backtest/test_fmp_refresh.py -q
"""

from __future__ import annotations

from datetime import date
import gzip
import json
from pathlib import Path
import sys

import pytest

_REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_REPO / "services"))
sys.path.insert(0, str(_REPO / "scripts" / "backtest"))

from backtesting import eviction  # noqa: E402
from backtesting.providers import fmp, refresh  # noqa: E402
from backtesting.providers.catalog import CatalogError  # noqa: E402
from backtesting.providers.ingest import LOCK_NAME  # noqa: E402
import fmp_ingest  # noqa: E402

OK = {"stop_reason": None, "scopes_incomplete": [], "scopes_not_run": 0}


class NoNetwork:
    def get(self, *_a, **_k):
        raise AssertionError("refresh-plan must not send a request")


class Env:
    def __init__(self, tmp: Path):
        self.tmp = tmp
        self.landing = tmp / "landing"
        self.landing.mkdir()
        self.ledger = tmp / "ledger.jsonl"
        self.forbidden = tmp / "data"
        self.forbidden.mkdir()
        self.universes = {}
        self._n = 0

    def adapter(self, **kw):
        kw = {"landing_root": self.landing, "ledger_path": self.ledger, **kw}
        return fmp.FmpAdapter(transport=NoNetwork(), secret_for_redaction="NOT-A-REAL-KEY-123", **kw)

    def universe(self, key: str, symbols: list[str]) -> Path:
        path = self.tmp / f"universe_{key}.txt"
        path.write_text("# test universe\n" + "\n".join(symbols) + "\n")
        self.universes[key] = path
        return path

    def land(self, dataset: str, day: str, responses=(), summary=OK) -> Path:
        """One ingest: ``responses`` is a list of (params, rows)."""
        d = self.landing / f"dataset={dataset}" / f"ingest_date={day}"
        (d / "responses").mkdir(parents=True)
        lines = []
        for params, rows in responses:
            self._n += 1
            name = f"responses/h{self._n:04d}.json.gz"
            (d / name).write_bytes(gzip.compress(json.dumps(rows).encode(), mtime=0))
            lines.append(json.dumps({"dataset": dataset, "params": params, "body_file": name, "problem": None,
                                     "request_hash": f"h{self._n:04d}"}))
        (d / "_manifest.jsonl").write_text("".join(line + "\n" for line in lines))
        if summary is not None:
            (d / "_summary.json").write_text(json.dumps(summary))
        return d

    def plan(self, as_of: str, datasets=None, **kw):
        kw.setdefault("universe_files", self.universes)
        kw.setdefault("forbidden_out", [self.forbidden])
        return refresh.plan_refresh(self.adapter(), as_of=date.fromisoformat(as_of), repo_root=_REPO,
                                    datasets=datasets, **kw)

    def item(self, as_of: str, dataset: str, **kw):
        (item,) = self.plan(as_of, [dataset], **kw).items
        return item

    def tree(self) -> dict[str, bytes]:
        return {str(p.relative_to(self.landing)): p.read_bytes() for p in self.landing.rglob("*") if p.is_file()}


@pytest.fixture
def env(tmp_path):
    return Env(tmp_path)


# ── the policy ──────────────────────────────────────────────────────────────
def test_every_catalog_dataset_has_exactly_one_rule():
    catalog = set(fmp.load_fmp_catalog())
    rules = set(refresh.FMP_RULES)
    assert catalog - rules == set(), (
        f"datasets without a refresh rule: {sorted(catalog - rules)}. Add one to FMP_RULES in "
        "services/backtesting/providers/refresh.py (on_demand/none is a valid rule)")
    assert rules - catalog == set(), f"rules for datasets not in the catalog: {sorted(rules - catalog)}"


def test_rules_are_well_formed():
    catalog = fmp.load_fmp_catalog()
    for name, rule in refresh.FMP_RULES.items():
        assert rule.cadence in refresh.CADENCES and rule.method in refresh.METHODS, name
        assert (rule.cadence == "on_demand") == (rule.method == "none"), name
        if rule.method == "calendar_symbols":
            assert rule.source in refresh.FMP_RULES and refresh.FMP_RULES[rule.source].method == "calendar_window"
            assert rule.universe in refresh.UNIVERSE_FILES and rule.market in ("US", "IN")
            assert set(catalog[name].markets) == {rule.market}, name  # the market guard agrees
        if rule.method == "full":
            assert catalog[name].scope == (), name
        for key, _ in rule.sets:
            assert key in catalog[name].scope, (name, key)


def test_doc10_cadences():
    rules = refresh.FMP_RULES
    assert rules["profile_bulk"].cadence == "monthly" and rules["stock_list"].cadence == "monthly"
    assert rules["splits_calendar"].cadence == rules["earnings_calendar"].cadence == "weekly"
    assert rules["dividends"].method == rules["dividends_in"].method == "universe_symbols"
    assert rules["dividends"].cadence == "monthly" and rules["dividends_calendar"].method == "none"
    assert rules["income_statement"].source == "earnings_calendar" and rules["income_statement"].cadence == "weekly"
    assert rules["eod_bulk"].method == "session_dates" and rules["income_statement_bulk"].cadence == "quarterly"
    assert rules["income_statement_in"].market == "IN" and rules["splits_in"].market == "IN"


def test_quarter_and_window_helpers():
    assert refresh.previous_quarters(date(2026, 12, 22)) == [(2026, 2), (2026, 3)]
    assert refresh.previous_quarters(date(2026, 4, 10)) == [(2025, 4), (2026, 1)]
    assert refresh.weekdays(date(2026, 12, 18), date(2026, 12, 21)) == [date(2026, 12, 18), date(2026, 12, 21)]
    windows = refresh.split_windows(date(2026, 11, 1), date(2026, 12, 10))
    assert windows[0] == (date(2026, 11, 1), date(2026, 11, 14)) and windows[-1][1] == date(2026, 12, 10)
    assert all((hi - lo).days < refresh.CALENDAR_WINDOW_DAYS for lo, hi in windows) and len(windows) == 3


# ── statuses ────────────────────────────────────────────────────────────────
def test_monthly_full_list_due_in_a_new_calendar_month(env):
    env.land("stock_list", "2026-11-30")
    assert env.item("2026-11-30", "stock_list").status == "NOT_DUE"
    item = env.item("2026-12-01", "stock_list")
    assert item.status == "DUE" and len(item.commands) == 1
    text = item.commands[0].text
    assert text == "python3 scripts/backtest/fmp_ingest.py fetch --dataset stock_list"
    assert "--yes" not in text and item.commands[0].est_calls == 1


def test_fixed_scope_reference(env):
    env.land("exchange_market_hours", "2026-10-02")
    cmd = env.item("2026-12-22", "exchange_market_hours").commands[0]
    assert "--set exchange=NSE,BSE,NYSE,NASDAQ,AMEX" in cmd.text and cmd.est_calls == 5


def test_no_baseline_and_on_demand(env):
    assert env.item("2026-12-22", "delisted_companies").status == "NO_BASELINE"
    assert env.item("2026-12-22", "income_statement").status == "NO_BASELINE"
    item = env.item("2026-12-22", "eod_full")
    assert item.status == "ON_DEMAND" and item.commands == []


def test_unfinished_ingest_is_reported_before_any_refresh(env):
    env.land("profile_bulk", "2026-11-03", summary={**OK, "stop_reason": "HTTP 429 received"})
    item = env.item("2026-12-22", "profile_bulk")
    assert item.status == "INCOMPLETE" and "HTTP 429" in item.detail
    assert item.commands[0].text.endswith("--dataset profile_bulk --ingest-date 2026-11-03")
    env.land("stock_list", "2026-11-03", summary=None)
    assert env.item("2026-12-22", "stock_list").status == "INCOMPLETE"
    plan = env.plan("2026-12-22", ["profile_bulk"])
    assert plan.due_commands == []  # a resume is never counted as a refresh


def test_running_fetch_is_named(env):
    env.land("symbol_changes", "2026-12-22", summary=None)
    (env.landing / LOCK_NAME).write_text(json.dumps({"pid": 1, "job_id": "symbol_changes@2026-12-22"}))
    plan = env.plan("2026-12-22", ["symbol_changes"])
    assert plan.running_job == "symbol_changes@2026-12-22" and plan.items[0].status == "RUNNING"


# ── calendars ───────────────────────────────────────────────────────────────
def test_calendar_window_continues_from_the_last_covered_day(env):
    env.land("earnings_calendar", "2026-12-10", [({"from": "2026-12-01", "to": "2026-12-10"}, [])])
    assert env.item("2026-12-15", "earnings_calendar").status == "NOT_DUE"
    item = env.item("2026-12-22", "earnings_calendar")
    assert item.status == "DUE" and len(item.commands) == 1
    assert "--set from=2026-12-11 --set to=2026-12-22" in item.commands[0].text


def test_a_calendar_without_ingests_proposes_its_first_week(env):
    item = env.item("2026-12-22", "splits_calendar")  # a calendar has no backfill
    assert item.status == "DUE" and "first window" in item.detail
    assert "--set from=2026-12-15 --set to=2026-12-22" in item.commands[0].text


def test_calendar_gap_is_split_into_windows_that_stay_under_the_cap(env):
    env.land("splits_calendar", "2026-10-31", [({"from": "2026-10-01", "to": "2026-10-31"}, [])])
    item = env.item("2026-12-22", "splits_calendar")
    assert len(item.commands) == 4  # 2026-11-01 .. 2026-12-22 in windows of 14 days
    assert "from=2026-11-01" in item.commands[0].text and "to=2026-12-22" in item.commands[-1].text
    for cmd in item.commands:  # one window per command: never a from x to cross product
        assert len(cmd.sets["from"]) == len(cmd.sets["to"]) == 1


def _earnings(env):
    rows = [{"symbol": "AAPL", "date": "2026-12-05"}, {"symbol": "MSFT", "date": "2026-12-23"},
            {"symbol": "ZZZZ", "date": "2026-12-06"}, {"symbol": "RELIANCE.NS", "date": "2026-12-06"},
            {"symbol": "JPM", "date": "2026-11-20"}, {"symbol": "TCS.NS", "date": "2026-12-07"}]
    env.land("earnings_calendar", "2026-12-22", [({"from": "2026-11-15", "to": "2026-12-22"}, rows)])
    env.universe("us", ["AAPL", "MSFT", "JPM"])
    env.universe("in_statements", ["RELIANCE.NS", "INFY.NS"])


def test_statements_refresh_symbols_with_an_earnings_date_since_the_last_ingest(env):
    _earnings(env)
    env.land("income_statement", "2026-12-01")
    item = env.item("2026-12-22", "income_statement")
    assert item.status == "DUE", item.detail
    (cmd,) = item.commands
    assert cmd.sets == {"symbol": ["AAPL"], "period": ["annual", "quarter"]}  # MSFT future, JPM before, ZZZZ not ours
    assert cmd.text.endswith("--dataset income_statement --symbols AAPL --set period=annual,quarter")
    assert cmd.est_calls == 2

    env.land("income_statement_in", "2026-12-01")
    (cmd_in,) = env.item("2026-12-22", "income_statement_in").commands
    assert cmd_in.sets["symbol"] == ["RELIANCE.NS"]  # TCS.NS is outside the statements universe


def test_statements_wait_for_the_calendar_and_need_a_universe(env):
    env.land("earnings_calendar", "2026-12-10", [({"from": "2026-12-01", "to": "2026-12-10"}, [])])
    env.land("cash_flow_statement", "2026-12-01")
    assert env.item("2026-12-22", "cash_flow_statement").status == "NEEDS_UNIVERSE"
    env.universe("us", ["AAPL"])
    item = env.item("2026-12-22", "cash_flow_statement")
    assert item.status == "WAITING" and "2026-12-11" in item.detail


def test_no_symbol_in_window_means_not_due(env):
    _earnings(env)
    env.universe("us", ["IBM"])
    env.land("earnings", "2026-12-01")
    assert env.item("2026-12-22", "earnings").status == "NOT_DUE"


def test_long_symbol_lists_go_to_a_file_outside_backtest_data(env, tmp_path):
    symbols = [f"S{i:03d}" for i in range(40)]
    env.land("earnings_calendar", "2026-12-22",
             [({"from": "2026-12-01", "to": "2026-12-22"}, [{"symbol": s, "date": "2026-12-10"} for s in symbols])])
    env.universe("us", symbols)
    env.land("balance_sheet_statement", "2026-12-01")
    item = env.item("2026-12-22", "balance_sheet_statement")
    assert item.status == "DUE" and item.commands == [] and "--symbols-out" in item.detail

    out = tmp_path / "symbols"
    out.mkdir()
    (cmd,) = env.item("2026-12-22", "balance_sheet_statement", symbols_out=out).commands
    written = out / "balance_sheet_statement-2026-12-22.txt"
    assert refresh.read_symbols(written) == symbols and cmd.symbols == 40 and cmd.est_calls == 80
    assert f"--symbols-file {written}" in cmd.text

    with pytest.raises(fmp.ProviderConfigError, match="inside backtest-data"):
        env.plan("2026-12-22", ["balance_sheet_statement"], symbols_out=env.forbidden)
    with pytest.raises(fmp.ProviderConfigError, match="not an existing directory"):
        env.plan("2026-12-22", ["balance_sheet_statement"], symbols_out=tmp_path / "missing")


# ── per-symbol, daily and bulk ──────────────────────────────────────────────
def test_dividends_monthly_over_the_universe_and_market_guard(env):
    env.land("dividends", "2026-11-02")
    env.land("dividends_in", "2026-11-02")
    path = env.universe("us", ["AAPL", "MSFT", "SPY"])
    item = env.item("2026-12-22", "dividends")
    assert item.status == "DUE" and f"--symbols-file {path}" in item.commands[0].text
    assert item.commands[0].est_calls == 3
    env.universe("in", ["RELIANCE.NS", "AAPL"])  # a US symbol in the Indian universe
    item = env.item("2026-12-22", "dividends_in")
    assert item.status == "ERROR" and "AAPL" in item.detail and item.commands == []


def test_eod_bulk_lists_missing_weekday_sessions(env):
    env.land("eod_bulk", "2026-12-18", [({"date": "2026-12-16"}, []), ({"date": "2026-12-17"}, [])])
    item = env.item("2026-12-22", "eod_bulk")
    assert item.status == "DUE" and item.commands[0].sets == {"date": ["2026-12-18", "2026-12-21"]}
    assert "--set date=2026-12-18,2026-12-21" in item.commands[0].text
    assert env.item("2026-12-18", "eod_bulk").status == "NOT_DUE"


def test_statement_bulk_quarterly_latest_two_quarters(env):
    env.land("income_statement_bulk", "2026-07-05")
    assert env.item("2026-09-30", "income_statement_bulk").status == "NOT_DUE"
    (cmd,) = env.item("2026-12-22", "income_statement_bulk").commands
    assert cmd.sets == {"year": ["2026"], "period": ["Q2", "Q3"]} and cmd.est_calls == 2


def test_statement_bulk_across_a_year_end_is_two_commands(env):
    env.land("income_statement_bulk", "2026-01-05")
    item = env.item("2026-04-10", "income_statement_bulk")
    assert [c.sets for c in item.commands] == [{"year": ["2025"], "period": ["Q4"]},
                                               {"year": ["2026"], "period": ["Q1"]}]


# ── the command ─────────────────────────────────────────────────────────────
def _run(env, *argv):
    extra = []
    for key, path in env.universes.items():
        extra += [f"--{key.replace('_', '-')}-universe", str(path)]
    return fmp_ingest.main(["refresh-plan", "--landing-root", str(env.landing), "--ledger", str(env.ledger),
                            *extra, *argv], adapter_factory=env.adapter)


def test_cli_prints_the_plan_and_writes_nothing(env, capsys):
    env.land("stock_list", "2026-11-02")
    env.land("splits_calendar", "2026-12-01", [({"from": "2026-11-20", "to": "2026-12-01"}, [])])
    env.universe("us", ["AAPL"])
    before = env.tree()
    assert _run(env, "--as-of", "2026-12-22") == 0
    out = capsys.readouterr().out
    assert "python3 scripts/backtest/fmp_ingest.py fetch --dataset stock_list" in out
    assert "--dataset splits_calendar --set from=2026-12-02 --set to=2026-12-15" in out
    assert "WITHOUT --yes" in out and "REFRESH PLAN ONLY" in out and " --yes\n" not in out
    assert "NO_BASELINE" in out and "ON_DEMAND" in out
    assert env.tree() == before and not env.ledger.exists()


def test_cli_one_dataset_json_and_bad_input(env, capsys):
    env.land("stock_list", "2026-11-02")
    assert _run(env, "--as-of", "2026-12-22", "--dataset", "stock_list", "--json") == 0
    data = json.loads(capsys.readouterr().out)
    assert [i["dataset"] for i in data["items"]] == ["stock_list"] and data["totals"]["commands"] == 1
    assert _run(env, "--dataset", "no_such_dataset") == 1
    assert "REFUSED" in capsys.readouterr().out
    assert _run(env, "--as-of", "2026-13-01") == 1


def test_unknown_dataset_is_refused(env):
    with pytest.raises(CatalogError):
        env.plan("2026-12-22", ["nope"])


# ── iCloud eviction ─────────────────────────────────────────────────────────
@pytest.fixture
def evict(monkeypatch):
    """Paths in ``state['evicted']`` look evicted to the real ``require_local``; a download clears them."""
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


def test_evicted_landing_files_stop_the_command_with_the_list(env, evict, capsys):
    ingest = env.land("splits_calendar", "2026-12-01", [({"from": "2026-11-20", "to": "2026-12-01"}, [])])
    evict["evicted"].add(ingest / "_summary.json")
    assert _run(env, "--as-of", "2026-12-22", "--dataset", "splits_calendar") == 1
    out = capsys.readouterr().out
    assert "REFUSED: 1 of 1 file(s) are iCloud-evicted" in out and "--hydrate" in out
    assert evict["downloads"] == []
    assert _run(env, "--as-of", "2026-12-22", "--dataset", "splits_calendar", "--hydrate") == 0
    assert evict["downloads"] == [ingest / "_summary.json"] and eviction.downloads_allowed() is False
