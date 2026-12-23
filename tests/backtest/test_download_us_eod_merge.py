"""Tests for the US EOD downloader's merge-on-promote fix (2026-12-22).

Before the fix, ``promote_all`` wrote each year group of the run's [start, end]
window straight over ``year={Y}/part-0.parquet``. An incremental run
(``--start 2026-07-01``) therefore replaced a full year with the window's rows
only; that is how SPY, TLT and GLD lost 2026-01-02 … 2026-06-30 on 2026-07-14
(docs/fmp/evidence/E03-S1-us-restore.md).

Offline: synthetic Yahoo fixtures in a temp directory; nothing is fetched.

Run:  python -m pytest tests/backtest/test_download_us_eod_merge.py -q
"""

from __future__ import annotations

from datetime import date, timedelta
import hashlib
import json
from pathlib import Path
import sys

import pandas as pd

_REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_REPO / "scripts" / "backtest"))

import download_us_eod as dl  # noqa: E402

DAYS = [d for d in (date(2024, 1, 1) + timedelta(n) for n in range(460)) if d.weekday() < 5]
START, END = DAYS[0], DAYS[-1]  # 2024-01-01 … 2025-04-03


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _setup(base: Path, raw: dict[str, bytes]) -> None:
    q = dl._quarantine_dir(base)
    (q / "source=yahoo").mkdir(parents=True, exist_ok=True)
    for sym, data in raw.items():
        (q / "source=yahoo" / f"{sym}.json").write_bytes(data)
    (q / "_validation_report.json").write_text(json.dumps({
        "symbols": {s: {"verdict": "PASS", "type": "etf", "first_date": None, "last_date": None}
                    for s in raw}}))


def _part(base: Path, sym: str, year: int) -> Path:
    return dl._lake_dir(base, sym, year) / "part-0.parquet"


def _dates(path: Path) -> list[date]:
    return list(pd.read_parquet(path)["timestamp"].dt.tz_convert(dl.NY_TZ).dt.date)


def test_incremental_window_keeps_earlier_rows_of_the_year(tmp_path: Path) -> None:
    """The 2026-07-14 failure: a later window must not drop the year's earlier rows."""
    _setup(tmp_path, {"SPY": dl._synthetic_yahoo("SPY", DAYS, 400.0)})
    dl.promote_all(tmp_path, START, END)
    full = _part(tmp_path, "SPY", 2025)
    n_full = len(_dates(full))
    sha_full = _sha(full)

    dl.promote_all(tmp_path, date(2025, 3, 1), END)  # incremental window

    assert len(_dates(full)) == n_full
    assert _sha(full) == sha_full  # nothing new, nothing differs → not rewritten


def test_restore_of_a_truncated_partition_is_byte_identical_to_a_full_promote(
        tmp_path: Path) -> None:
    """A partition holding only the window rows (the damaged state) is repaired by
    a promote over the whole year, and equals what a full promote writes."""
    raw = {"SPY": dl._synthetic_yahoo("SPY", DAYS, 400.0)}
    ref, damaged = tmp_path / "ref", tmp_path / "damaged"
    for b in (ref, damaged):
        _setup(b, raw)
    dl.promote_all(ref, START, END)

    dl.promote_all(damaged, START, date(2024, 12, 31))  # 2024 intact
    # 2025 as the old code left it after a --start 2025-03-01 run: window rows
    # only, prev_close shifted inside the window (first row NaN).
    full_2025 = pd.read_parquet(_part(ref, "SPY", 2025))
    in_window = [d >= date(2025, 3, 1) for d in _dates(_part(ref, "SPY", 2025))]
    window = full_2025[in_window].reset_index(drop=True)
    window["prev_close"] = window["close"].shift(1)
    _part(damaged, "SPY", 2025).parent.mkdir(parents=True, exist_ok=True)
    window.to_parquet(_part(damaged, "SPY", 2025), index=False)
    assert _dates(_part(damaged, "SPY", 2025))[0] >= date(2025, 3, 1)

    result = dl.promote_all(damaged, date(2025, 1, 1), END)

    assert _sha(_part(damaged, "SPY", 2025)) == _sha(_part(ref, "SPY", 2025))
    assert _sha(_part(damaged, "SPY", 2024)) == _sha(_part(ref, "SPY", 2024))
    # The window's first row had no prev_close; the merge recomputes it and logs that.
    derived = [c for c in result["conflicts"] if c["kind"] == "derived"]
    assert len(derived) == 1 and derived[0]["existing"] is None


def test_prev_close_is_seeded_from_the_previous_year(tmp_path: Path) -> None:
    _setup(tmp_path, {"SPY": dl._synthetic_yahoo("SPY", DAYS, 400.0)})
    dl.promote_all(tmp_path, START, date(2024, 12, 31))
    dl.promote_all(tmp_path, date(2025, 1, 1), END)
    last_2024 = pd.read_parquet(_part(tmp_path, "SPY", 2024))["close"].iloc[-1]
    first_2025 = pd.read_parquet(_part(tmp_path, "SPY", 2025)).iloc[0]
    assert first_2025["prev_close"] == last_2024


def test_differing_source_value_keeps_existing_and_is_logged(tmp_path: Path) -> None:
    _setup(tmp_path, {"SPY": dl._synthetic_yahoo("SPY", DAYS, 400.0)})
    dl.promote_all(tmp_path, START, END)
    target = _part(tmp_path, "SPY", 2025)
    before = pd.read_parquet(target)
    sha_before = _sha(target)

    # Source re-bases adj_close (e.g. a later dividend): every adj value differs.
    raw = json.loads(dl._synthetic_yahoo("SPY", DAYS, 400.0))
    res = raw["chart"]["result"][0]
    res["indicators"]["adjclose"][0]["adjclose"] = [
        v * 0.99 for v in res["indicators"]["adjclose"][0]["adjclose"]]
    (dl._quarantine_dir(tmp_path) / "source=yahoo" / "SPY.json").write_text(json.dumps(raw))

    result = dl.promote_all(tmp_path, date(2025, 1, 1), END)

    assert _sha(target) == sha_before  # existing values kept, file not rewritten
    pd.testing.assert_frame_equal(pd.read_parquet(target), before)
    src = [c for c in result["conflicts"] if c["kind"] == "source"]
    assert len(src) == len(before)
    assert {c["column"] for c in src} == {"adj_close"}
    assert all(c["kept"] == "existing" for c in src)
    log = json.loads((dl._quarantine_dir(tmp_path) / "_promote_log.json").read_text())
    assert len(log["conflicts"]) == len(src)
    assert log["files_written"] == 0


def test_new_dates_are_appended_without_duplicates(tmp_path: Path) -> None:
    early = [d for d in DAYS if d <= date(2025, 2, 14)]
    _setup(tmp_path, {"SPY": dl._synthetic_yahoo("SPY", early, 400.0)})
    dl.promote_all(tmp_path, START, END)
    _setup(tmp_path, {"SPY": dl._synthetic_yahoo("SPY", DAYS, 400.0)})  # later fetch, more days

    dl.promote_all(tmp_path, date(2025, 2, 1), END)  # overlaps 2025-02-03 … 02-14

    got = _dates(_part(tmp_path, "SPY", 2025))
    want = [d for d in DAYS if d.year == 2025]
    assert got == want
    assert len(got) == len(set(got))


def test_symbol_subset_run_does_not_shrink_the_universe_reference(tmp_path: Path) -> None:
    raw = {s: dl._synthetic_yahoo(s, DAYS, 100.0) for s in ("SPY", "TLT", "GLD", "QQQ")}
    _setup(tmp_path, raw)
    dl.promote_all(tmp_path, START, END)
    _setup(tmp_path, {"SPY": raw["SPY"]})  # validation report now lists SPY only

    dl.promote_all(tmp_path, date(2025, 3, 1), END)

    ref = json.loads((tmp_path / "reference" / "us_universe.json").read_text())
    assert ref["promoted"] == ["GLD", "QQQ", "SPY", "TLT"]
    assert set(ref["symbols"]) == {"GLD", "QQQ", "SPY", "TLT"}
    assert ref["range"] == {"start": START.isoformat(), "end": END.isoformat()}


def test_merge_year_partition_unit() -> None:
    ts = pd.to_datetime(["2025-01-02 16:00", "2025-01-03 16:00", "2025-01-06 16:00"]) \
        .tz_localize(dl.NY_TZ)

    def frame(idx: list[int], close: list[float]) -> pd.DataFrame:
        n = len(idx)
        return pd.DataFrame({
            "timestamp": ts[idx], "symbol": "X", "isin": None, "market": "US", "segment": "EQ",
            "interval": "1d", "open": close, "high": close, "low": close, "close": close,
            "adj_close": close, "volume": [1] * n, "prev_close": [float("nan")] * n,
            "delivery_qty": None, "delivery_pct": None, "source": "yahoo",
            "trust_level": "MEDIUM"})[dl.PARQUET_SCHEMA_COLS]

    existing = frame([1], [11.0])
    new = frame([0, 1, 2], [10.0, 99.0, 12.0])  # 2025-01-03 differs from existing
    merged, conflicts, changed = dl.merge_year_partition(existing, new, seed_close=9.0)
    assert changed
    assert list(merged["close"]) == [10.0, 11.0, 12.0]  # existing 11.0 kept
    assert list(merged["prev_close"]) == [9.0, 10.0, 11.0]
    cols = sorted(c["column"] for c in conflicts if c["kind"] == "source")
    assert cols == ["adj_close", "close", "high", "low", "open"]
