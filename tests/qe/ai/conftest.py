"""qe.ai test guards: no test may reach a network or construct an AWS client.

Every qe.ai test runs against the deterministic FakeLLM. These autouse patches
make an accidental real call fail loudly instead of spending money.
"""

from pathlib import Path
import socket

import numpy as np
import pandas as pd
import pytest

from qe.data.panel import Panel


def make_panel(n_days: int = 520, n_syms: int = 60, seed: int = 5) -> Panel:
    """Same construction as the engine parity fixture (tests/qe/test_parity_*)."""
    rng = np.random.default_rng(seed)
    dates = pd.date_range("2023-06-01", periods=n_days, freq="B", tz="Asia/Kolkata")
    syms = [f"S{i:03d}" for i in range(n_syms)]
    close = pd.DataFrame(
        100 * np.exp(np.cumsum(rng.normal(0.0003, 0.018, (n_days, n_syms)), 0)),
        index=dates,
        columns=syms,
    )
    turn = close * pd.DataFrame(rng.uniform(1e5, 1e6, close.shape), index=dates, columns=syms)
    deliv = pd.DataFrame(rng.uniform(20, 80, close.shape), index=dates, columns=syms)
    return Panel(close=close, turnover=turn, delivery=deliv)


@pytest.fixture(scope="session")
def synthetic_panel() -> Panel:
    """Shared read-only panel (test_ai_tools_pit asserts tools never mutate it)."""
    return make_panel()


def write_lake(root: Path, panel: Panel) -> Path:
    """Materialize a panel as an on-disk lake in the real bhavcopy layout."""
    for sym in panel.close.columns:
        close = panel.close[sym]
        df = pd.DataFrame(
            {
                "timestamp": close.index + pd.Timedelta(hours=15, minutes=30),
                "symbol": sym,
                "market": "NSE",
                "segment": "EQ",
                "interval": "1d",
                "close": close.to_numpy(),
                "volume": (panel.turnover[sym] / close).to_numpy(),
                "delivery_pct": panel.delivery[sym].to_numpy(),
                "source": "synthetic",
                "trust_level": "TEST",
            }
        )
        for year, part in df.groupby(df["timestamp"].dt.year):
            d = (
                root / "ohlcv" / "market=NSE" / "segment=EQ" / f"symbol={sym}" / "interval=1d"
                / f"year={year}"
            )  # fmt: skip
            d.mkdir(parents=True, exist_ok=True)
            part.to_parquet(d / "part-0.parquet", index=False)
    return root


def _refuse(*_args, **_kwargs):
    raise RuntimeError("network / AWS access is forbidden in qe.ai tests")


@pytest.fixture(autouse=True)
def _no_network(monkeypatch):
    monkeypatch.setattr(socket.socket, "connect", _refuse)
    monkeypatch.setattr(socket.socket, "connect_ex", _refuse)
    try:
        import boto3
    except ImportError:
        return
    monkeypatch.setattr(boto3, "client", _refuse)


@pytest.fixture()
def synthetic_lake(tmp_path, synthetic_panel) -> Path:
    return write_lake(tmp_path / "lake", synthetic_panel)


# --- session calendar ----------------------------------------------------------------
# run_research needs a session calendar (freshness guard). Tests run in a tmp base_dir
# without governance/calendars, so — ONLY when the default calendar version has no file
# there — they get a synthetic Mon-Fri calendar. A base_dir that has a real calendar file
# (or any other version, or a tampered file) goes through the REAL loader unchanged.


def synthetic_weekday_calendar(version: str = "v1"):
    from datetime import date, timedelta

    from qe.data.session_calendar import SessionCalendar, SessionInfo

    start, end = date(2020, 1, 1), date(2030, 12, 31)
    entries, d = [], start
    while d <= end:
        wk = d.weekday() < 5
        entries.append(
            SessionInfo(
                d, wk, "REGULAR" if wk else "HOLIDAY", d if wk else None, "test",
                "synthetic test calendar", version, "CONFIRMED",
                "TEST_SESSION" if wk else "TEST_WEEKEND",
            )
        )  # fmt: skip
        d += timedelta(days=1)
    return SessionCalendar(version, (start, end), entries, {"synthetic": True})


@pytest.fixture(scope="session")
def _synthetic_calendar():
    return synthetic_weekday_calendar()


@pytest.fixture(autouse=True)
def _default_session_calendar(monkeypatch, _synthetic_calendar):
    from qe.ai.orchestration import graph
    from qe.data.session_calendar import calendar_path

    real = graph.load_session_calendar

    def loader(version, base_dir):
        if version == graph.DEFAULT_CALENDAR_VERSION and not calendar_path(version, base_dir).exists():
            return _synthetic_calendar
        return real(version, base_dir)

    monkeypatch.setattr(graph, "load_session_calendar", loader)
