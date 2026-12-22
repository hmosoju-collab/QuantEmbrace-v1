"""Tests for the E12-S3 reconciliation of FMP Indian splits with the detector ledger.

What is proven:
    * the declared gate: HIGH-confidence match rate against a 90% threshold; MEDIUM reported only
    * match on same instrument + ex-date + factor within 2.5%; a same-day pair whose product matches
    * every disagreement kind: RATIO_MISMATCH, DATE_MISMATCH, LEDGER_ONLY, FMP_ONLY (with the
      detector-threshold note), and the reasons a ledger event is not compared
    * the window bounds both sides
    * end to end: curated preview Parquet -> script main -> JSON with the agreed contract + Markdown,
      and the ledger file is not changed

Offline — fixtures and temp directories only. The real ledger is read once (read-only) to prove
the loader reads its format.

Run:  python -m pytest tests/backtest/test_reconcile_corporate_actions.py -q
"""

from __future__ import annotations

from datetime import UTC, date, datetime
import hashlib
import json
from pathlib import Path
import sys

import pytest

_REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_REPO / "services"))
sys.path.insert(0, str(_REPO / "scripts" / "backtest"))

from backtesting import reference_tables as rt  # noqa: E402
from backtesting.providers.promote import write_parquet_files  # noqa: E402
import reconcile_corporate_actions as rec  # noqa: E402

REL, HDFC, COFORGE, TINY, ODD, NOFMP = ("INE002A01018@NSE", "INE040A01034@NSE", "INE591G01017@NSE",
                                         "INE000X00001@NSE", "INE000Y00001@NSE", "INE000Z00001@NSE")
ROWS = [
    {"instrument_id": REL, "provider_symbols": {"nse": "RELIANCE", "fmp": "RELIANCE.NS"}},
    {"instrument_id": HDFC, "provider_symbols": {"nse": "HDFCBANK", "fmp": "HDFCBANK.NS"}},
    {"instrument_id": COFORGE, "provider_symbols": {"nse": "COFORGE", "fmp": "COFORGE.NS"}},
    {"instrument_id": TINY, "provider_symbols": {"nse": "TINY", "fmp": "TINY.NS"}},
    {"instrument_id": ODD, "provider_symbols": json.dumps({"nse": "ODD", "fmp": "ODD.NS"})},
    {"instrument_id": NOFMP, "provider_symbols": {"nse": "NOFMP"}},
]
INSTRUMENTS = rec.Instruments.from_rows(ROWS, build_id="inst-test")
REQUESTED = {"RELIANCE.NS", "HDFCBANK.NS", "COFORGE.NS", "TINY.NS"}  # ODD.NS was not asked for


def L(symbol, when, ratio, confidence="HIGH", kind=None):
    return rec.LedgerEvent(symbol, date.fromisoformat(when), kind or ("SPLIT_OR_BONUS" if ratio < 1 else "CONSOLIDATION"),
                           ratio, confidence)


def F(iid, when, num, den, seq=0, kind=None):
    return rec.FmpEvent(iid, date.fromisoformat(when), kind or ("SPLIT_OR_BONUS" if num > den else "CONSOLIDATION"),
                        den / num, float(num), float(den), seq)


def _run(ledger, fmp, **kw):
    return rec.reconcile(ledger, fmp, INSTRUMENTS, requested=REQUESTED, **kw)


def test_matches_and_every_kind_of_disagreement():
    ledger = [
        L("RELIANCE", "2024-10-28", 0.5),  # match
        L("COFORGE", "2025-06-04", 0.2),  # match
        L("HDFCBANK", "2025-08-26", 0.5),  # match
        L("HDFCBANK", "2019-09-19", 0.5),  # FMP has 0.2 on that date -> ratio mismatch
        L("RELIANCE", "2020-03-02", 0.333333),  # FMP has it 2 days later -> date mismatch
        L("COFORGE", "2021-01-04", 0.1, confidence="MEDIUM"),  # nothing at FMP -> ledger only (MEDIUM)
        L("ODD", "2022-01-03", 0.5),  # not requested -> not compared
        L("NOFMP", "2022-01-03", 0.5),  # no FMP symbol -> not compared
        L("GHOST", "2022-01-03", 0.5),  # not in the master -> not compared
        L("RELIANCE", "2019-08-23", 0.5),  # before the window
    ]
    fmp = [
        F(REL, "2024-10-28", 2, 1), F(COFORGE, "2025-06-04", 5, 1),
        F(HDFC, "2025-08-26", 2, 1),
        F(HDFC, "2019-09-19", 5, 1),
        F(REL, "2020-03-04", 3, 1),
        F(TINY, "2023-05-05", 11, 10),  # FMP only, below the detector's threshold
        F(TINY, "2024-05-06", 2, 1),  # FMP only, the detector could have seen it
        F(REL, "2017-09-07", 2, 1),  # outside the window: ignored
        F(ODD, "2023-01-02", 2, 1),  # FMP only (ODD is in our NSE lake even though it was not requested)
        rec.FmpEvent(REL, date(2023, 7, 20), "DEMERGER", 0.95, None, None),  # not a share-count row
    ]
    out = _run(ledger, fmp)
    s = out["summary"]
    assert (s["ledger_events"], s["ledger_events_in_window"], s["compared_high"], s["compared_medium"]) == (10, 9, 5, 1)
    assert (s["matched_high"], s["matched_medium"], s["match_rate_high"]) == (3, 0, 0.6)
    assert out["gate"] == {"rule": rec.GATE_RULE, "threshold": 0.9, "verdict": "FAIL"}
    assert s["not_compared"] == {
        "its FMP symbol was not in the splits_in request list": 1, "no instrument for the NSE symbol in the instrument master": 1,
        "the instrument has no FMP symbol": 1}
    assert s["by_kind"] == {"DATE_MISMATCH": 1, "FMP_ONLY": 3, "LEDGER_ONLY": 1, "MATCH": 3, "RATIO_MISMATCH": 1}
    assert (s["fmp_rows"], s["fmp_share_count_rows"], s["fmp_share_count_rows_in_window"]) == (10, 9, 8)
    assert (s["fmp_only"], s["fmp_only_detectable"]) == (3, 2)
    got = {(d["symbol"], d["ex_date"], d["kind"]) for d in out["disagreements"]}
    assert got == {("HDFCBANK", "2019-09-19", "RATIO_MISMATCH"), ("RELIANCE", "2020-03-02", "DATE_MISMATCH"),
                   ("COFORGE", "2021-01-04", "LEDGER_ONLY"), ("TINY", "2023-05-05", "FMP_ONLY"),
                   ("TINY", "2024-05-06", "FMP_ONLY"), ("ODD", "2023-01-02", "FMP_ONLY")}
    by = {(d["symbol"], d["kind"]): d for d in out["disagreements"]}
    assert set(out["disagreements"][0]) == {"symbol", "ex_date", "kind", "ledger", "fmp", "note"}
    assert by[("RELIANCE", "DATE_MISMATCH")]["note"] == "FMP's date is +2 calendar day(s) from the ledger's"
    assert by[("HDFCBANK", "RATIO_MISMATCH")]["fmp"] == "SPLIT_OR_BONUS 5:1, factor 0.2 on 2019-09-19"
    assert by[("HDFCBANK", "RATIO_MISMATCH")]["ledger"] == "SPLIT_OR_BONUS price ratio 0.5 (HIGH)"
    assert by[("COFORGE", "LEDGER_ONLY")]["fmp"] is None
    tiny = {d["ex_date"]: d["note"] for d in out["disagreements"] if d["symbol"] == "TINY"}
    assert "below the detector's threshold" in tiny["2023-05-05"]
    assert tiny["2024-05-06"] == "the detector could have seen this move; check the NSE closes on that date"
    assert [d["ex_date"] for d in out["disagreements"]] == sorted(d["ex_date"] for d in out["disagreements"])
    json.dumps(out)  # serialisable as is


def test_a_same_day_pair_whose_product_matches_is_a_match_and_tolerance_is_2_5_percent():
    ledger = [L("HDFCBANK", "2025-08-26", 0.25), L("RELIANCE", "2024-10-28", 0.5), L("COFORGE", "2025-06-04", 0.2)]
    fmp = [F(HDFC, "2025-08-26", 2, 1, seq=0), F(HDFC, "2025-08-26", 2, 1, seq=1),  # bonus 1:1 and split 2:1
           rec.FmpEvent(REL, date(2024, 10, 28), "SPLIT_OR_BONUS", 0.512, 1.953, 1.0),  # 2.4% off: still a match
           rec.FmpEvent(COFORGE, date(2025, 6, 4), "SPLIT_OR_BONUS", 0.2052, 4.873, 1.0)]  # 2.6% off: mismatch
    out = _run(ledger, fmp)
    assert out["summary"]["by_kind"] == {"MATCH": 1, "MATCH_COMBINED": 1, "RATIO_MISMATCH": 1}
    assert out["summary"]["fmp_only"] == 0  # rows a disagreement already names are not listed twice


@pytest.mark.parametrize(("matched", "verdict"), [(9, "PASS"), (8, "FAIL"), (10, "PASS")])
def test_the_gate_threshold_is_90_percent_of_high_events(matched, verdict):
    days = [f"2024-0{m}-0{d}" for m in range(1, 6) for d in (2, 3)]  # ten distinct dates
    ledger = [L("RELIANCE", day, 0.5) for day in days] + [L("COFORGE", "2024-07-01", 0.5, confidence="MEDIUM")]
    fmp = [F(REL, day, 2, 1) for day in days[:matched]]
    out = _run(ledger, fmp)
    assert out["gate"]["verdict"] == verdict and out["summary"]["compared_medium"] == 1
    assert out["summary"]["match_rate_medium"] == 0.0


def test_nothing_comparable_is_no_data():
    out = _run([L("GHOST", "2024-01-02", 0.5), L("RELIANCE", "2024-01-02", 0.5, confidence="MEDIUM")], [])
    assert out["gate"]["verdict"] == "NO_DATA" and out["summary"]["match_rate_high"] is None


def test_detectable_follows_ca_detect_1():
    assert rec.detectable(0.5) == (True, "")
    assert rec.detectable(1 / 1.1)[0] is False and "below the detector's threshold" in rec.detectable(1 / 1.1)[1]
    assert rec.detectable(0.6)[0] is False and "clean ratios" in rec.detectable(0.6)[1]
    assert rec.detectable(2.0) == (True, "") and rec.detectable(1 / 3) == (True, "")
    assert rec.THRESHOLD == 0.9 and rec.TOLERANCE == 0.025 and rec.WINDOW == (date(2019, 8, 26), date(2026, 9, 30))


def test_the_real_ledger_reads_and_is_the_one_the_gate_names():
    header, events = rec.load_ledger(rec.LEDGER)
    assert header["version"] == "v1" and header["entries"] == len(events) > 0
    assert {e.kind for e in events} <= {"SPLIT_OR_BONUS", "CONSOLIDATION"}
    assert {e.confidence for e in events} <= {"HIGH", "MEDIUM"}


# ── end to end through the script ────────────────────────────────────────────
def _preview(tmp: Path) -> Path:
    def row(iid, when, num, den):
        return {"instrument_id": iid, "action_type": "SPLIT_OR_BONUS", "ex_date": date.fromisoformat(when), "action_seq": 0,
                "announcement_date": None, "record_date": None, "payment_date": None, "ratio_numerator": float(num),
                "ratio_denominator": float(den), "cash_amount": None, "currency": None, "price_factor": den / num,
                "corroboration": "SINGLE_SOURCE", "provider": "fmp", "provider_dataset": "splits_in",
                "raw_ref": "quarantine/fmp/dataset=splits_in/ingest_date=2026-12-22#" + "a" * 64,
                "retrieved_at": datetime(2026, 12, 22, 17, tzinfo=UTC), "schema_version": 2}
    rows = [row(REL, "2024-10-28", 2, 1), row(HDFC, "2025-08-26", 2, 1)]
    rt.validate_rows(rt.CORPORATE_ACTIONS, rows)
    out = tmp / "preview"
    write_parquet_files(rt.CORPORATE_ACTIONS.all_columns(), {"market=NSE/part-0.parquet": rows}, out,
                        metadata={"schema_version": "2", "table": "reference/corporate_actions/dataset=splits_in",
                                  "provider_dataset": "splits_in", "curator_version": "1+instruments=inst-test"})
    return out


def test_main_writes_the_json_contract_and_the_markdown(tmp_path, monkeypatch):
    pytest.importorskip("pyarrow")
    ledger = tmp_path / "ledger.json"
    ledger.write_text(json.dumps({"version": "v1", "digest": "d" * 8, "detector": "ca_detect/1", "entries": [
        {"symbol": "RELIANCE", "ex_date": "2024-10-28", "kind": "SPLIT_OR_BONUS", "snapped_ratio": 0.5, "confidence": "HIGH"},
        {"symbol": "HDFCBANK", "ex_date": "2025-08-26", "kind": "SPLIT_OR_BONUS", "snapped_ratio": 0.5, "confidence": "HIGH"},
        {"symbol": "COFORGE", "ex_date": "2025-06-04", "kind": "SPLIT_OR_BONUS", "snapped_ratio": 0.2, "confidence": "MEDIUM"},
    ]}))
    before = hashlib.sha256(ledger.read_bytes()).hexdigest()
    universe = tmp_path / "universe.txt"
    universe.write_text("RELIANCE.NS\nHDFCBANK.NS\nCOFORGE.NS\n")
    monkeypatch.setattr(rec, "load_instruments", lambda root, build: (INSTRUMENTS, "inst-test"))
    out_md, out_json = tmp_path / "r.md", tmp_path / "r.json"
    notes = tmp_path / "notes.md"
    notes.write_text("- COFORGE: checked by hand.\n")
    assert rec.main(["--fmp", str(_preview(tmp_path)), "--ledger", str(ledger), "--universe", str(universe),
                     "--out-md", str(out_md), "--out-json", str(out_json), "--notes", str(notes)]) == 0
    doc = json.loads(out_json.read_text())
    assert {"generated_utc", "gate", "summary", "disagreements"} <= set(doc)
    assert set(doc["gate"]) == {"rule", "threshold", "verdict"} and doc["gate"]["verdict"] == "PASS"
    assert doc["summary"]["matched_high"] == 2 and doc["summary"]["compared_medium"] == 1
    assert doc["disagreements"] == [{"symbol": "COFORGE", "ex_date": "2025-06-04", "kind": "LEDGER_ONLY",
                                     "ledger": "SPLIT_OR_BONUS price ratio 0.2 (MEDIUM)", "fmp": None,
                                     "note": "no FMP share-count row for this instrument within 5 days"}]
    assert doc["inputs"]["fmp"]["ingest"] == ["quarantine/fmp/dataset=splits_in/ingest_date=2026-12-22"]
    assert doc["inputs"]["gate_declared_utc"] == rec.GATE_DECLARED_UTC
    datetime.strptime(doc["generated_utc"], "%Y-%m-%dT%H:%M:%SZ")
    md = out_md.read_text()
    assert "**Verdict: PASS**" in md and rec.GATE_TEXT in md and "| COFORGE | 2025-06-04 | LEDGER_ONLY |" in md
    assert md.rstrip().endswith("## Reviewer notes\n\nWritten after the results were seen. They explain disagreements; "
                                "they do not change the gate or the verdict.\n\n- COFORGE: checked by hand.")
    assert hashlib.sha256(ledger.read_bytes()).hexdigest() == before  # the ledger is never written


def test_a_preview_at_another_schema_version_is_refused(tmp_path):
    pytest.importorskip("pyarrow")
    preview = _preview(tmp_path)
    import pyarrow.parquet as pq

    file = preview / "market=NSE/part-0.parquet"
    table = pq.read_table(file, partitioning=None)
    pq.write_table(table.replace_schema_metadata({b"schema_version": b"1"}), file)
    with pytest.raises(SystemExit, match="schema_version '1', this script reads 2"):
        rec.read_fmp(preview)
    with pytest.raises(SystemExit, match="no Parquet file"):
        rec.read_fmp(tmp_path / "empty")
