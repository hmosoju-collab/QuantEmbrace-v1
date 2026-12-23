"""Tests for the E10-S2 NSE cross-check (``scripts/backtest/fmp_nse_crosscheck.py``).

What is proven:
    * ``.NS`` rows are read from a real (fake-transport) ``eod_bulk`` ingest, verified, and
      joined to NSE symbols by exact suffix removal; ``.BO`` and foreign rows are counted only
    * agreement is judged per date under the probe's rule (0.1%), with symbols one side lacks
      counted, never guessed
    * every disagreement is classified: FMP showing the last traded price, a stale previous
      close, a constant adjustment factor, or unexplained
    * session-date corroboration flags a holiday echo (FMP repeating the previous date) and
      a disagreement with calendar v1
    * the flat ``disagreements`` list has the shape the E14-S2 report reads

Offline — a scripted transport and temp directories; pandas only for the lake frames.

Run:  python -m pytest tests/backtest/test_fmp_nse_crosscheck.py -q
"""

from __future__ import annotations

from datetime import date
import json
from pathlib import Path
import sys

import pytest

pd = pytest.importorskip("pandas")

_REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_REPO / "services"))
sys.path.insert(1, str(_REPO))
sys.path.insert(2, str(_REPO / "scripts" / "backtest"))

from backtesting.providers import fmp  # noqa: E402
from backtesting.providers.transport import RawResponse  # noqa: E402
import fmp_nse_crosscheck as xc  # noqa: E402

KEY = "XCHECK-TEST-KEY-0123456789"
HEADER = '"symbol","date","open","low","high","close","adjClose","volume"\n'


def _csv(day: str, rows: list[tuple[str, float, int]]) -> bytes:
    body = "".join(f'"{s}","{day}",{c},{c},{c},{c},{c},{v}\n' for s, c, v in rows)
    return (HEADER + body).encode()


class FakeBulk:
    auth = "header"

    def __init__(self, by_date: dict[str, bytes]):
        self.by_date = by_date

    def get(self, path, params, cap):
        assert path == "eod-bulk"
        body = self.by_date[params["date"]]
        return RawResponse(200, {}, body, len(body), False, 0.0)


def test_bulk_rows_reads_only_ns_rows_from_a_verified_ingest(tmp_path):
    data = tmp_path / "data"
    transport = FakeBulk({"2026-06-15": _csv("2026-06-15", [("INFY.NS", 1500.0, 10), ("INFY.BO", 1501.0, 5),
                                                            ("AAPL", 200.0, 7), ("M&M.NS", 3000.0, 9)])})
    adapter = fmp.FmpAdapter(landing_root=data / "quarantine" / "fmp", data_root=data,
                             registry_path=tmp_path / "reg.toml", ledger_path=tmp_path / "usage.jsonl",
                             transport=transport, secret_for_redaction=KEY, pace_s=0.0, sleep=lambda _s: None)
    ingest = adapter.ingest_dir("eod_bulk", date(2026, 12, 22))
    adapter.fetch(adapter.plan("eod_bulk", {"items": [{"date": "2026-06-15"}]}), ingest)
    by_date, totals = xc.bulk_rows(ingest, ingest_ref="quarantine/fmp/dataset=eod_bulk/ingest_date=2026-12-22")
    assert totals == {"responses": 1, "rows": 4, "ns_rows": 2, "bo_rows": 1}
    parsed = xc.parse_bulk_ns(by_date["2026-06-15"])
    assert parsed == {"INFY": {"date": "2026-06-15", "close": 1500.0, "open": 1500.0, "volume": 10.0},
                      "M&M": {"date": "2026-06-15", "close": 3000.0, "open": 3000.0, "volume": 9.0}}


def _lake(rows: list[tuple[str, str, float, float]]) -> pd.DataFrame:
    return pd.DataFrame([{"symbol": s, "date": date.fromisoformat(d), "close": c, "prev_close": p, "open": c,
                          "volume": 1} for s, d, c, p in rows])


CAL = {date(2026, 6, 15): ("CONFIRMED", True, "NSE_FILE_SELF_DATED"),
       date(2026, 6, 16): ("CONFIRMED", True, "NSE_FILE_SELF_DATED"),
       date(2026, 6, 17): ("CONFIRMED", True, "NSE_FILE_SELF_DATED"),
       date(2026, 6, 18): ("CONFIRMED", False, "HOLIDAY_STALE_FILE_CONTINUITY")}


def test_compare_judges_each_date_and_classifies_every_disagreement():
    days = ["2026-06-15", "2026-06-16", "2026-06-17"]
    lake_rows, bulk = [], {d: {} for d in days}
    for i, d in enumerate(days):
        for n in range(200):  # 200 symbols that agree to the paisa
            lake_rows.append((f"S{n}", d, 100.0 + i, 99.0 + i))
            bulk[d][f"S{n}"] = {"date": d, "close": 100.0 + i, "open": None, "volume": None}
        lake_rows.append(("ADJ", d, 1000.0 + i, 999.0))   # FMP applies a constant 0.923 factor
        bulk[d]["ADJ"] = {"date": d, "close": round(0.923 * (1000.0 + i), 4), "open": None, "volume": None}
    lake_rows += [("LTP", "2026-06-16", 50.0, 49.0), ("STALE", "2026-06-17", 80.0, 75.0),
                  ("ODD", "2026-06-17", 10.0, 10.0), ("LAKEONLY", "2026-06-17", 1.0, 1.0)]
    bulk["2026-06-16"]["LTP"] = {"date": "2026-06-16", "close": 50.4, "open": None, "volume": None}
    bulk["2026-06-17"]["STALE"] = {"date": "2026-06-17", "close": 75.0, "open": None, "volume": None}
    bulk["2026-06-17"]["ODD"] = {"date": "2026-06-17", "close": 11.0, "open": None, "volume": None}
    bulk["2026-06-17"]["FMPONLY"] = {"date": "2026-06-17", "close": 5.0, "open": None, "volume": None}
    raw = {"2026-06-16": {"LTP": {"last": 50.4, "close": 50.0, "prev": 49.0}}}
    res = xc.compare(bulk, _lake(lake_rows), raw_by_date=raw, calendar=CAL)
    kinds = {x["symbol"]: x["kind"] for x in res["disagreement_list"]}
    assert kinds == {"ADJ": "constant_factor", "LTP": "fmp_is_last_price", "STALE": "fmp_is_prev_close",
                     "ODD": "unexplained"}
    assert res["disagreement_kinds"] == {"constant_factor": 3, "fmp_is_last_price": 1, "fmp_is_prev_close": 1,
                                         "unexplained": 1}
    d17 = next(p for p in res["per_date"] if p["date"] == "2026-06-17")
    assert (d17["matched"], d17["fmp_only"], d17["lake_only"]) == (203, 1, 1)
    assert d17["agree_within_0_1pct"] == pytest.approx(200 / 203, abs=1e-6)
    assert d17["corroborated"] is False  # 98.5% < 99%
    d15 = next(p for p in res["per_date"] if p["date"] == "2026-06-15")
    assert d15["corroborated"] is True and d15["calendar_v1"].startswith("CONFIRMED session")
    assert res["rel_diff_buckets"][">5%"] == 5  # ADJ x3 (7.7%), STALE (6.25%), ODD (10%); LTP (0.8%) is not


def test_a_bar_fmp_readjusted_for_a_later_split_is_named_as_such():
    splits = {"TECHM": [("2026-11-30", 0.5), ("2015-03-19", 0.25)], "CCAVENUE": [("2026-10-13", 10.0)]}
    assert xc.split_factor_after(splits, "TECHM", "2026-06-15") == 0.5
    assert xc.split_factor_after(splits, "TECHM", "2026-12-01") is None
    bulk = {"2026-06-15": {"TECHM": {"date": "2026-06-15", "close": 712.8, "open": None, "volume": None},
                           "CCAVENUE": {"date": "2026-06-15", "close": 137.9, "open": None, "volume": None}}}
    lake = _lake([("TECHM", "2026-06-15", 1425.6, 1429.2), ("CCAVENUE", "2026-06-15", 13.79, 13.5)])
    res = xc.compare(bulk, lake, raw_by_date={}, calendar=CAL, splits=splits)
    assert res["disagreement_kinds"] == {"fmp_adjusted_for_later_split": 2}
    res = xc.compare(bulk, lake, raw_by_date={}, calendar=CAL)
    # without FMP's split list the cause is only a suspicion: a simple factor
    assert res["disagreement_kinds"] == {"simple_factor_no_fmp_split_record": 2}


def test_session_corroboration_spots_a_holiday_echo_and_a_calendar_disagreement():
    rows = lambda d, c: [{"symbol": f"S{n}.NS", "date": d, "close": c + n, "volume": 100 + n} for n in range(50)]  # noqa: E731
    raw = {"2026-06-17": rows("2026-06-17", 10.0),
           "2026-06-18": rows("2026-06-18", 10.0),     # identical to the 17th: FMP echoes a holiday
           "2026-06-16": rows("2026-06-16", 9.0)}
    out = {r["date"]: r for r in xc.session_corroboration(raw, CAL)}
    assert out["2026-06-18"]["share_identical_to_previous_date"] == 1.0
    assert out["2026-06-18"]["fmp_says_session"] is False and out["2026-06-18"]["agreement"] == "agree"
    assert out["2026-06-17"]["fmp_says_session"] is True and out["2026-06-17"]["agreement"] == "agree"
    cal = dict(CAL) | {date(2026, 6, 16): ("CONFIRMED", False, "HOLIDAY_NO_FILE_CONTINUITY")}
    out = {r["date"]: r for r in xc.session_corroboration(raw, cal)}
    assert out["2026-06-16"]["agreement"] == "DISAGREE"  # FMP has fresh bars on a day we call closed


def test_disagreements_list_has_the_shape_the_standing_report_reads(tmp_path):
    rep = {"disagreements": [{"symbol": "ODD", "date": "2026-06-17", "kind": "unexplained", "fmp": 11.0, "ours": 10.0,
                              "root": "corrected", "rel_diff": 0.1}]}
    path = tmp_path / "x.json"
    path.write_text(json.dumps(rep))
    item = json.loads(path.read_text())["disagreements"][0]
    assert {"symbol", "date", "kind", "fmp", "ours"} <= set(item)


# ── the standing report (E14-S2) ─────────────────────────────────────────────
def test_standing_report_shows_missing_sources_and_lists_every_kind(tmp_path):
    import fmp_disagreement_report as dr

    page = dr.render({"nse_prices": None, "nse_corporate_actions": None, "us_prices": None}, now="T")
    assert page.count("not yet available") >= 3 and "never changes the primary" in page
    nse = {"generated_utc": "G1", "verdict": "DISAGREES", "rule": {"text": "the rule"},
           "roots": {"corrected": {"matched": 100, "agree_within_0_1pct": 0.97}, "legacy": {"verdict": "DISAGREES"}},
           "sessions": [{"date": "2026-06-26", "agreement": "DISAGREE", "calendar_v1": "CONFIRMED non-session",
                         "fmp_ns_rows": 2400}],
           "disagreements": [{"symbol": "ODD", "date": "2026-06-17", "kind": "unexplained", "fmp": 11.0, "ours": 10.0,
                              "rel_diff": 0.1}]}
    ca = {"generated_utc": "G2", "gate": {"rule": "r", "threshold": 0.9, "verdict": "PASS"}, "summary": {"events": 3},
          "disagreements": [{"symbol": "RELIANCE", "ex_date": "2023-07-20", "kind": "fmp_missing", "ledger": None,
                             "fmp": "demerger?", "note": "a|b"}]}
    page = dr.render({"nse_prices": nse, "nse_corporate_actions": ca, "us_prices": None}, now="T")
    assert "| ODD | 2026-06-17 | unexplained | 11.0 | 10.0 | 0.1 |" in page
    assert "| RELIANCE | 2023-07-20 | fmp_missing |  | demerger? | a\\|b |" in page  # pipes escaped
    assert "2026-06-26 (DISAGREE" in page and "Gate **PASS**" in page
    out = tmp_path / "r.md"
    assert dr.main(["--out", str(out)]) == 0 and out.read_text().startswith("# E14-S2")
