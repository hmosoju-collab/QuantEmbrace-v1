"""Data freshness guard (session-calendar version): a research run refuses, BEFORE any
LLM client exists, when the data it would actually use is more than
MAX_RESEARCH_DATA_STALENESS_TRADING_DAYS confirmed SESSIONS behind the requested
as_of. Sessions come from the versioned NSE calendar; weekdays are never counted
and an unsettled date refuses instead of being guessed.

This is data freshness only. Whether each piece of evidence was knowable by the
cutoff (look-ahead) is a separate control, tested in test_ai_tools_pit and
test_ai_schemas.
"""

from datetime import date, timedelta
import json
from pathlib import Path

from pinned_world import make_calendar, pin
import pytest
import yaml

from qe.ai.cli import main
from qe.ai.config import DataSourceConfig, ModelProfile, ResearchRunConfig
from qe.ai.llm import FakeLLM, SpendNotAllowed
from qe.ai.orchestration import (
    MAX_RESEARCH_DATA_STALENESS_TRADING_DAYS as MAX_STALE,
)
from qe.ai.orchestration import (
    ResearchRunRefused,
    graph,
    run_research,
)
from qe.ai.tools import ResearchData
from qe.config import DataConfig, RunConfig, StrategyConfig, UniverseConfig
from qe.data.panel import Panel
from qe.data.session_calendar import load_calendar
from qe.journal import read_journal

REPO = Path(__file__).resolve().parents[3]
BOOK = RunConfig(
    name="book",
    mode="sim",
    start_date=date(2024, 1, 1),
    end_date=date(2025, 6, 1),
    universe=UniverseConfig(symbols=None),
    data=DataConfig(lake_root="unused"),
    strategy=StrategyConfig(factor="delivery", top_n=40, k=10),
)


def d(s: str) -> date:
    return date.fromisoformat(s)


@pytest.fixture(scope="module")
def v1():
    """The committed NSE calendar (governance/calendars/nse-session-v1.json), digest-checked."""
    return load_calendar("v1", REPO)


def _cfg(backend: str = "fake", data_source: dict | None = None) -> ResearchRunConfig:
    return ResearchRunConfig(
        name="fresh",
        book_config="unused.yaml",
        research_mode="FAST",
        backend=backend,
        quick_model=ModelProfile(model_id="m-quick", tier="quick"),
        deep_model=ModelProfile(model_id="m-deep", tier="deep"),
        max_symbols=2,
        data_source=DataSourceConfig(**data_source) if data_source else None,
    )


def _add_weekdays(x: date, n: int) -> date:
    while n:
        x += timedelta(days=1)
        n -= x.weekday() < 5
    return x


@pytest.fixture()
def friday_panel(synthetic_panel) -> Panel:
    """The synthetic panel cut at a Friday, so the weekday arithmetic reads plainly."""
    pos = max(i for i in range(451) if synthetic_panel.date_at(i).weekday() == 4)
    cut = slice(0, pos + 1)
    return Panel(
        close=synthetic_panel.close.iloc[cut],
        turnover=synthetic_panel.turnover.iloc[cut],
        delivery=synthetic_panel.delivery.iloc[cut],
    )


@pytest.fixture()
def made_clients(monkeypatch) -> list[str]:
    """Record every LLM client the run builds (the real creation path, patched)."""
    made: list[str] = []

    def factory(cfg, *, allow_spend, runtime_client=None):
        made.append(cfg.backend)
        return FakeLLM()

    monkeypatch.setattr(graph, "build_client", factory)
    return made


def _research(tmp_path, panel, as_of, *, backend="fake", allow_spend=False, client=None, cfg=None):
    return run_research(
        cfg or _cfg(backend),
        as_of=as_of,
        base_dir=tmp_path,
        book=BOOK,
        data=ResearchData(panel, "ds-test", {}),
        client=client,
        allow_spend=allow_spend,
    )


def _manifest(res) -> dict:
    return next(r["data"] for r in read_journal(res.journal_path) if r["type"] == "RUN_MANIFEST")


# --- the real NSE calendar (v1) -----------------------------------------------------


def test_current_research_date_is_fresh(v1):
    assert graph.check_data_freshness(d("2026-09-30"), d("2026-09-30"), v1) == 0


def test_a_holiday_is_not_a_session(v1):
    # 2026-09-14 is a confirmed holiday: the old weekday count said Fri -> Mon = 1
    assert graph.check_data_freshness(d("2026-09-14"), d("2026-09-11"), v1) == 0
    # 2026-03-31 is a confirmed holiday: Mon 03-30 -> Wed 04-01 is ONE session, not two
    assert graph.check_data_freshness(d("2026-04-01"), d("2026-03-30"), v1) == 1


def test_ordinary_weekends_do_not_count(v1):
    assert graph.check_data_freshness(d("2026-09-27"), d("2026-09-25"), v1) == 0  # Fri -> Sun
    assert graph.check_data_freshness(d("2026-09-28"), d("2026-09-25"), v1) == 1  # Fri -> Mon


def test_five_sessions_allowed_six_refused(v1):
    assert MAX_STALE == 5  # the threshold is unchanged
    assert graph.check_data_freshness(d("2026-09-28"), d("2026-09-21"), v1) == 5  # 22,23,24,25,28
    with pytest.raises(ResearchRunRefused, match=r"staleness_trading_days=6 "):
        graph.check_data_freshness(d("2026-09-28"), d("2026-09-18"), v1)


def test_v1_has_no_confirmed_special_session_so_none_is_assumed(v1):
    for x in ("2026-02-01", "2025-02-01", "2024-05-18"):
        assert v1.session_info(d(x)).status != "CONFIRMED" or not v1.session_info(d(x)).is_session


@pytest.mark.parametrize(
    "requested,actual",
    [
        ("2026-02-02", "2026-01-30"),  # 2026-01-31 / 02-01 are UNVERIFIED (possible special session)
        ("2026-10-01", "2026-09-30"),  # beyond the calendar's coverage: UNKNOWN
    ],
)
def test_unsettled_calendar_dates_refuse_instead_of_guessing(v1, requested, actual):
    with pytest.raises(ResearchRunRefused, match="the calendar cannot settle"):
        graph.check_data_freshness(d(requested), d(actual), v1)


def test_data_dated_on_a_non_session_refuses(v1):
    # the original lake has a row for 2026-09-14 (a holiday): data not built against this calendar
    with pytest.raises(ResearchRunRefused, match="not a trading session"):
        graph.check_data_freshness(d("2026-09-15"), d("2026-09-14"), v1)


def test_refusal_message_states_what_was_and_was_not_done(v1):
    with pytest.raises(ResearchRunRefused) as exc:
        graph.check_data_freshness(d("2026-09-30"), d("2026-07-14"), v1)
    msg = str(exc.value)
    for line in (
        "requested_as_of=2026-09-30",
        "actual_data_date=2026-07-14",
        "confirmed sessions, calendar v1",
        "maximum_allowed_staleness_trading_days=5",
        "calendar_version=v1",
        "materially stale",
        "No LLM client was created. No LLM request was made. No cost was incurred.",
    ):
        assert line in msg


def test_no_data_is_refused(v1):
    with pytest.raises(ResearchRunRefused, match="actual_data_date=none"):
        graph.check_data_freshness(d("2026-09-30"), None, v1)


def test_weekday_counting_no_longer_exists():
    assert not hasattr(graph, "trading_days_behind")


# --- a synthetic calendar: special sessions, holidays -------------------------------------


def test_a_confirmed_special_session_counts():
    sat = d("2026-04-04")
    cal = make_calendar("s1", special=frozenset({sat}))
    assert sat.weekday() == 5
    assert graph.check_data_freshness(d("2026-04-06"), d("2026-04-02"), cal) == 3  # Fri + Sat special + Mon
    plain = make_calendar("s2")
    assert graph.check_data_freshness(d("2026-04-06"), d("2026-04-02"), plain) == 2  # Fri + Mon


def test_unverified_and_unknown_dates_refuse_never_guess():
    sat = d("2026-04-04")
    for cal in (
        make_calendar("u1", unverified=frozenset({sat})),
        make_calendar("u2", unknown=frozenset({sat})),
    ):
        with pytest.raises(ResearchRunRefused, match="the calendar cannot settle"):
            graph.check_data_freshness(d("2026-04-06"), d("2026-04-02"), cal)
    # an unsettled date OUTSIDE the staleness window does not matter
    cal = make_calendar("u3", unverified=frozenset({sat}))
    assert graph.check_data_freshness(d("2026-04-02"), d("2026-04-02"), cal) == 0


def test_holidays_do_not_count_as_stale_sessions():
    hol = frozenset({d("2026-04-01"), d("2026-04-02")})
    cal = make_calendar("h1", holidays=hol)
    assert graph.check_data_freshness(d("2026-04-03"), d("2026-03-31"), cal) == 1  # only the 3rd


# --- calendar integrity ---------------------------------------------------------------------


def _copy_v1(base: Path) -> Path:
    dest = base / "governance" / "calendars"
    dest.mkdir(parents=True)
    (dest / "nse-session-v1.json").write_text((REPO / "governance/calendars/nse-session-v1.json").read_text())
    return dest / "nse-session-v1.json"


def test_an_untouched_calendar_copy_loads(tmp_path):
    _copy_v1(tmp_path)
    assert graph.load_session_calendar("v1", tmp_path).version == "v1"


def test_a_changed_calendar_digest_is_refused(tmp_path, friday_panel, made_clients):
    path = _copy_v1(tmp_path)
    raw = json.loads(path.read_text())
    day = next(e for e in raw["entries"] if e["calendar_date"] == "2026-03-31")
    day["is_session"], day["session_type"] = True, "REGULAR"  # make a holiday look like a session
    day["governing_session_date"] = "2026-03-31"
    path.write_text(json.dumps(raw))
    last = friday_panel.date_at(len(friday_panel.index) - 1)
    with pytest.raises(ResearchRunRefused, match="digest mismatch"):
        _research(tmp_path, friday_panel, last)
    assert made_clients == []


def test_a_missing_calendar_is_refused_with_no_weekday_fallback(tmp_path, friday_panel, made_clients):
    last = friday_panel.date_at(len(friday_panel.index) - 1)
    src = {"dataset": "x", "lake_root": "x", "snapshot_id": "ds-0123456789abcdef", "calendar_version": "v9"}
    with pytest.raises(ResearchRunRefused, match="session calendar unusable"):
        _research(tmp_path, friday_panel, last, cfg=_cfg(data_source=src))
    assert made_clients == []  # even for perfectly fresh data: no calendar, no run


# --- run_research: the guard runs before the LLM client exists ----------------------------------


def test_fresh_data_runs_and_journals_its_freshness(tmp_path, friday_panel, made_clients):
    last = friday_panel.date_at(len(friday_panel.index) - 1)
    res = _research(tmp_path, friday_panel, last)
    m = _manifest(res)
    assert m["decision_date"] == last.isoformat()
    f = m["data_freshness"]
    assert (f["staleness_trading_days"], f["max_staleness_trading_days"]) == (0, 5)
    assert f["counted_in"] == "confirmed sessions" and f["calendar_version"] == "v1"
    assert len(f["calendar_digest"]) == 64
    assert made_clients == ["fake"]


@pytest.mark.parametrize("days", [1, 2])
def test_weekend_as_of_uses_fridays_data(tmp_path, friday_panel, made_clients, days):
    last = friday_panel.date_at(len(friday_panel.index) - 1)
    res = _research(tmp_path, friday_panel, last + timedelta(days=days))
    m = _manifest(res)
    assert m["decision_date"] == last.isoformat()
    assert m["data_freshness"]["staleness_trading_days"] == 0


def test_exactly_the_threshold_runs(tmp_path, friday_panel, made_clients):
    last = friday_panel.date_at(len(friday_panel.index) - 1)
    res = _research(tmp_path, friday_panel, _add_weekdays(last, MAX_STALE))
    m = _manifest(res)
    assert m["decision_date"] == last.isoformat()
    assert m["data_freshness"]["staleness_trading_days"] == MAX_STALE
    assert made_clients == ["fake"]


def test_beyond_the_threshold_creates_no_client_and_writes_nothing(
    tmp_path, friday_panel, made_clients
):
    last = friday_panel.date_at(len(friday_panel.index) - 1)
    with pytest.raises(ResearchRunRefused, match="materially stale"):
        _research(tmp_path, friday_panel, _add_weekdays(last, MAX_STALE + 1))
    assert made_clients == []
    assert not (tmp_path / "journals").exists()
    assert not (tmp_path / "reports").exists()


def test_stale_data_never_invokes_an_existing_client(tmp_path, friday_panel):
    client = FakeLLM()
    last = friday_panel.date_at(len(friday_panel.index) - 1)
    with pytest.raises(ResearchRunRefused):
        _research(tmp_path, friday_panel, last + timedelta(days=60), client=client)
    assert client.requests == []


def test_no_usable_row_is_refused(tmp_path, friday_panel, made_clients):
    first = friday_panel.date_at(0)
    with pytest.raises(ResearchRunRefused, match="actual_data_date=none"):
        _research(tmp_path, friday_panel, first - timedelta(days=1))
    assert made_clients == []


def test_allow_llm_spend_does_not_bypass_the_guard(tmp_path, friday_panel, made_clients):
    last = friday_panel.date_at(len(friday_panel.index) - 1)
    with pytest.raises(ResearchRunRefused):
        _research(
            tmp_path, friday_panel, last + timedelta(days=60), backend="anthropic", allow_spend=True
        )
    assert made_clients == []


def test_a_real_backend_without_the_spend_flag_is_refused_first(tmp_path, friday_panel, made_clients):
    last = friday_panel.date_at(len(friday_panel.index) - 1)
    with pytest.raises(SpendNotAllowed):
        _research(tmp_path, friday_panel, last, backend="anthropic", allow_spend=False)
    assert made_clients == []


# --- python -m qe.ai research -----------------------------------------------------------------


def _write_configs(base, backend: str, data_source: dict | None = None) -> str:
    (base / "configs").mkdir()
    book = {
        "name": "delivery-book-paper",
        "mode": "paper",
        "start_date": "2024-01-01",
        "end_date": "2027-12-31",
        "universe": {"market": "NSE", "segment": "EQ", "symbols": None},
        "data": {"lake_root": "lake", "interval": "1d"},
        "strategy": {"kind": "factor_book", "factor": "delivery", "top_n": 40, "k": 10},
    }
    ai = {
        "name": "fresh-cli",
        "book_config": "configs/book.yaml",
        "research_mode": "FAST",
        "backend": backend,
        "quick_model": {"model_id": "m-quick", "tier": "quick"},
        "deep_model": {"model_id": "m-deep", "tier": "deep"},
        "max_symbols": 2,
    }
    if data_source:
        ai["data_source"] = data_source
    (base / "configs" / "book.yaml").write_text(yaml.safe_dump(book))
    (base / "configs" / "ai.yaml").write_text(yaml.safe_dump(ai))
    return "configs/ai.yaml"


def test_cli_refuses_a_stale_lake_even_with_the_spend_flag(
    synthetic_lake, synthetic_panel, made_clients, capsys
):
    base = synthetic_lake.parent
    cfg = _write_configs(base, backend="anthropic", data_source=pin(base))
    last = synthetic_panel.date_at(len(synthetic_panel.index) - 1)
    as_of = (last + timedelta(days=30)).isoformat()
    argv = ["research", "--config", cfg, "--as-of", as_of, "--base-dir", str(base)]
    assert main([*argv, "--allow-llm-spend"]) == 2
    err = capsys.readouterr().err
    assert "data freshness guard" in err and f"actual_data_date={last.isoformat()}" in err
    assert "calendar_version=t1" in err and "No LLM client was created" in err
    assert made_clients == []
    assert not (base / "journals").exists() and not (base / "reports").exists()


def test_cli_refuses_when_the_lake_has_no_data(tmp_path, made_clients, capsys):
    cfg = _write_configs(tmp_path, backend="fake")
    argv = ["research", "--config", cfg, "--as-of", "2026-09-30", "--base-dir", str(tmp_path)]
    assert main(argv) == 2
    err = capsys.readouterr().err
    assert "actual_data_date=none" in err and "no market data files" in err
    assert made_clients == []
    assert not (tmp_path / "journals").exists()
