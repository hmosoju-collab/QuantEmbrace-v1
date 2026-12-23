"""Corporate-action detector v2 (ca_detect/2) and ledger v2 — beside v1, never replacing it.

What is proven:
    * a split on a volatile day is detected: market-adjusted close ratio, and the opening gap
      (the base price is adjusted before the open); v1 misses both
    * an FMP row without an NSE price break is NOT an action; it is listed as FMP-only
    * FMP corroboration raises confidence; FMP terms inside the price band enter only as MEDIUM
    * a same-day split + bonus becomes two actions only when FMP supplies a component
    * demotions: opened on the old price basis (ZEEL-like), tick-size artefacts (UVSL-like)
    * the v2 ledger is digest-checked and written once; v1's reader refuses it (fail closed)
    * v1 is unchanged: the committed nse-ca-v1.json still verifies with its original digest, and
      the v1 detector's output on the same panels is what it was

Offline — synthetic panels only; the real v1 ledger is read (read-only).
"""

from datetime import date
import json
from pathlib import Path

import pandas as pd
import pytest

from qe.ai.tools.corporate_actions import LedgerError, detect, read_ledger
from qe.ai.tools.corporate_actions_v2 import (
    SCHEMA_V2,
    FmpRow,
    build_ledger_doc,
    detect_v2,
    read_ledger_v2,
    save_ledger_doc,
)

REPO = Path(__file__).resolve().parents[3]
V1 = REPO / "governance" / "corporate_actions" / "nse-ca-v1.json"
V1_DIGEST = "f2cef1499d9b5e84dc84db5dac8ee01712bdc20b3883801282e9293f5cc835c9"
EX = 300
SYM = "S001"


def _frames(panel):
    close = panel.close.copy()
    volume = panel.turnover / panel.close
    open_ = close.shift(1)  # every stock opens at the previous close unless a test says otherwise
    return open_, close, volume


def _event(
    open_,
    close,
    volume,
    *,
    ratio,
    close_move=1.0,
    open_move=1.0,
    sym=SYM,
    row=EX,
    volume_follows=True,
):
    """A share-count change of ``ratio`` at ``row``: the level shifts by ``ratio`` from the open,
    then the stock moves ``open_move`` at the open and ``close_move`` by the close (idiosyncratic)."""
    j = close.columns.get_loc(sym)
    prev = close.iat[row - 1, j]
    close.iloc[row:, j] *= ratio * close_move
    open_.iloc[row + 1 :, j] = close.iloc[row:-1, j].to_numpy()
    open_.iat[row, j] = prev * ratio * open_move
    if volume_follows:
        volume.iloc[row:, j] /= ratio
    return open_, close, volume


def _day(panel, row=EX) -> date:
    return pd.Timestamp(panel.close.index[row]).date()


# --- detection ------------------------------------------------------------------------


def test_split_on_a_volatile_market_day_is_detected_by_the_market_adjusted_close(synthetic_panel):
    o, c, v = _frames(synthetic_panel)
    c.iloc[EX:] *= 1.045  # every stock closes +4.5% (under v1's 5% market guard)
    o.iloc[EX + 1 :] = c.shift(1).iloc[EX + 1 :]
    o, c, v = _event(
        o, c, v, ratio=0.5, open_move=1.045
    )  # S001: 0.5 x 1.045 = 0.5225 at open and close
    assert not [a for a in detect(c, v) if a.symbol == SYM]  # v1 misses it
    (a,) = [a for a in detect_v2(o, c, v).actions if a.symbol == SYM]
    assert (a.ex_date, a.snapped_ratio, a.snap_measure, a.confidence) == (
        _day(synthetic_panel),
        0.5,
        "close_adj",
        "HIGH",
    )
    assert abs(a.price_ratio / 0.5 - 1) > 0.025 and abs(a.market_adjusted_ratio / 0.5 - 1) <= 0.025


def test_split_with_an_intraday_move_is_detected_by_the_opening_gap(synthetic_panel):
    o, c, v = _frames(synthetic_panel)  # TATASTEEL 2022-07-28: opened 0.1023, closed 0.1046
    o, c, v = _event(o, c, v, ratio=0.1, open_move=1.022, close_move=1.046)
    assert not [a for a in detect(c, v) if a.symbol == SYM]
    (a,) = [a for a in detect_v2(o, c, v).actions if a.symbol == SYM]
    assert (a.snapped_ratio, a.snap_measure, a.kind, a.confidence) == (
        0.1,
        "open_gap_adj",
        "SPLIT_OR_BONUS",
        "HIGH",
    )
    assert a.volume_corroborated and not a.fmp_corroborated


def test_an_fmp_row_without_a_price_break_is_not_added(synthetic_panel):
    o, c, v = _frames(synthetic_panel)
    d = _day(synthetic_panel)
    res = detect_v2(o, c, v, {"S002": [FmpRow(d, 0.5, "SPLIT_OR_BONUS", "2:1")]})
    assert not [a for a in res.actions if a.symbol == "S002"]
    (f,) = res.fmp_only
    assert (f.symbol, f.ex_date, f.detectable) == ("S002", d, True)
    assert "no break" in f.reason


def test_an_fmp_row_below_the_threshold_or_in_a_data_gap_is_listed_with_its_reason(synthetic_panel):
    o, c, v = _frames(synthetic_panel)
    c.iloc[EX - 1, c.columns.get_loc("S003")] = float("nan")
    rows = {
        "S002": [FmpRow(_day(synthetic_panel), 0.8, "SPLIT_OR_BONUS", "5:4")],
        "S003": [FmpRow(_day(synthetic_panel), 0.5, "SPLIT_OR_BONUS", "2:1")],
    }
    res = detect_v2(o, c, v, rows)
    reasons = {f.symbol: f.reason for f in res.fmp_only}
    assert "below the detection threshold" in reasons["S002"]
    assert "gap in our data" in reasons["S003"]
    assert not res.actions


def test_fmp_corroboration_raises_confidence_and_fmp_alone_never_does_more(synthetic_panel):
    o, c, v = _frames(synthetic_panel)
    o, c, v = _event(o, c, v, ratio=0.5, volume_follows=False)
    (plain,) = detect_v2(o, c, v).actions
    assert plain.confidence == "MEDIUM"
    (backed,) = detect_v2(
        o, c, v, {SYM: [FmpRow(_day(synthetic_panel), 0.5, "SPLIT_OR_BONUS", "2:1")]}
    ).actions
    assert (backed.confidence, backed.fmp_corroborated, backed.price_evidence) == (
        "HIGH",
        True,
        "STRICT",
    )


def test_fmp_terms_inside_the_price_band_enter_only_as_medium(synthetic_panel):
    o, c, v = _frames(
        synthetic_panel
    )  # AARTIDRUGS 2020-09-30: 4:1 bonus, open and close at +5% circuit
    o, c, v = _event(o, c, v, ratio=0.25, open_move=1.05, close_move=1.05)
    assert not detect_v2(o, c, v).actions  # NSE prices alone: nothing within 2.5%
    (a,) = detect_v2(
        o, c, v, {SYM: [FmpRow(_day(synthetic_panel), 0.25, "SPLIT_OR_BONUS", "4:1")]}
    ).actions
    assert (a.snapped_ratio, a.confidence, a.price_evidence) == (
        0.25,
        "MEDIUM",
        "WITHIN_BAND_OF_FMP",
    )


def test_same_day_split_and_bonus_is_two_actions_only_with_evidence_for_both(synthetic_panel):
    o, c, v = _frames(synthetic_panel)  # BAJFINANCE 2025-06-16: 2:1 split and 4:1 bonus, 0.1 in all
    o, c, v = _event(o, c, v, ratio=0.1)
    d = _day(synthetic_panel)
    (one,) = detect_v2(o, c, v).actions
    assert one.snapped_ratio == 0.1 and one.component is None

    split_only = detect_v2(o, c, v, {SYM: [FmpRow(d, 0.5, "SPLIT_OR_BONUS", "2:1")]}).actions
    assert [(a.snapped_ratio, a.component, a.confidence) for a in split_only] == [
        (0.5, "FMP_ROW", "HIGH"),
        (0.2, "RESIDUAL", "MEDIUM"),
    ]
    assert all(a.day_ratio == 0.1 for a in split_only)

    both = detect_v2(
        o,
        c,
        v,
        {SYM: [FmpRow(d, 0.5, "SPLIT_OR_BONUS", "2:1"), FmpRow(d, 0.2, "SPLIT_OR_BONUS", "5:1")]},
    ).actions
    assert sorted((a.snapped_ratio, a.component, a.confidence) for a in both) == [
        (0.2, "FMP_ROW", "HIGH"),
        (0.5, "FMP_ROW", "HIGH"),
    ]


def test_a_crash_that_opened_on_the_old_basis_is_demoted(synthetic_panel):
    o, c, v = _frames(synthetic_panel)  # ZEEL 2024-01-23: opened -11%, closed -34% (0.6636)
    j = c.columns.get_loc(SYM)
    prev = c.iat[EX - 1, j]
    c.iloc[EX:, j] *= 0.6636
    o.iloc[:, j] = c.iloc[:, j].shift(1)
    o.iat[EX, j] = prev * 0.8864
    v.iloc[EX, j] *= 4
    assert [a.symbol for a in detect(c, v)] == [SYM]  # v1 flagged it
    res = detect_v2(o, c, v)
    assert not res.actions
    (dm,) = res.demoted
    assert dm.symbol == SYM and "old price basis" in dm.reason


def test_a_one_tick_move_on_a_penny_stock_is_demoted(synthetic_panel):
    o, c, v = _frames(synthetic_panel)  # UVSL: 0.10 -> 0.05 is a "1:2 split" to a ratio test
    j = c.columns.get_loc(SYM)
    c.iloc[:, j] = 0.10
    c.iloc[EX:, j] = 0.05
    o.iloc[:, j] = c.iloc[:, j].shift(1)
    o.iat[EX, j] = 0.05
    assert [a.symbol for a in detect(c, v)] == [SYM]  # v1 flagged it
    res = detect_v2(o, c, v)
    assert not res.actions and "tick-size artefact" in res.demoted[0].reason


# --- the ledger file ------------------------------------------------------------------


def _doc(panel):
    o, c, v = _event(*_frames(panel), ratio=0.5)
    return build_ledger_doc(
        "t2",
        "ds-0123456789abcdef",
        detect_v2(o, c, v),
        header={"what_changed": ["test"]},
        provenance={},
        summary={"entries": 1},
    )


def test_v2_ledger_round_trips_is_written_once_and_detects_edits(synthetic_panel, tmp_path):
    doc = _doc(synthetic_panel)
    path = save_ledger_doc(doc, tmp_path / "nse-ca-t2.json")
    back = read_ledger_v2(path)
    assert (
        back["schema"] == SCHEMA_V2
        and back["digest"] == doc["digest"]
        and len(back["entries"]) == 1
    )
    for key in ("symbol", "ex_date", "kind", "confidence", "snapped_ratio", "price_ratio"):
        assert (
            key in back["entries"][0]
        )  # v1's core fields, so the reconciliation reads v2 unchanged
    with pytest.raises(FileExistsError):
        save_ledger_doc(doc, path)
    raw = json.loads(path.read_text())
    raw["entries"][0]["confidence"] = "MEDIUM"
    path.write_text(json.dumps(raw))
    with pytest.raises(LedgerError, match="digest mismatch"):
        read_ledger_v2(path)


def test_the_v1_reader_refuses_a_v2_ledger(synthetic_panel, tmp_path):
    path = save_ledger_doc(_doc(synthetic_panel), tmp_path / "nse-ca-t2.json")
    with pytest.raises(LedgerError, match="unsupported ledger schema"):
        read_ledger(path)  # a consumer pinned to v1's reader fails closed; switching is deliberate


# --- v1 is unchanged ------------------------------------------------------------------


def test_the_committed_v1_ledger_is_unchanged():
    led = read_ledger(V1)  # recomputes the digest from the entries
    assert (led.version, led.digest, len(led.entries)) == ("v1", V1_DIGEST, 249)
    assert json.loads(V1.read_text())["detector"] == "ca_detect/1"


def test_v1_detection_does_not_depend_on_v2(synthetic_panel):
    o, c, v = _event(*_frames(synthetic_panel), ratio=0.2)
    before = [a.to_json() for a in detect(c, v)]
    detect_v2(o, c, v, {SYM: [FmpRow(_day(synthetic_panel), 0.2, "SPLIT_OR_BONUS", "5:1")]})
    assert [a.to_json() for a in detect(c, v)] == before
    assert [(a["snapped_ratio"], a["confidence"]) for a in before] == [(0.2, "HIGH")]
