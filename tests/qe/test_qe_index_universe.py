"""Tests for ``qe.data.universe``: S&P 500 members on a date from pinned snapshots (story E16-S1).

The instruments build is written with the promote writers in the instrument master's schema 2 and
pinned with the real ``instrument_master.snapshot``; the membership build is written with the
membership curator's own Parquet writer and pinned with the real ``promote.snapshot_build``.
Everything lives under tmp_path.

What is proven:
    * members on a date, delisted names included; unknown starts counted only when the caller says
      so (no default), and the choice is recorded
    * one ticker held by two companies: each spell gets the holder valid on the date; an id whose
      DAY-precision row does not cover the date is withheld; the renamed-in rule uses the listing date
    * an unmapped member is counted, never dropped
    * a membership build mapped with another instruments build is refused
    * eligibility opt-ins, previews and tampered files fail closed; a dress-rehearsal approval, on the
      membership build or on the evidence the instruments build was made from, is treated as a preview
    * parity with services/backtesting/us_universe.py (no renames, no current list) on the same builds
"""

from __future__ import annotations

from datetime import UTC, date, datetime
import json
from pathlib import Path
import re

import pytest

pytest.importorskip("pyarrow")

from backtesting import instrument_master as im
from backtesting.instrument_resolver import InstrumentResolver
from backtesting.providers import promote
from backtesting.providers.fmp import curators_reference as cr
from backtesting.providers.registry import REHEARSAL_APPROVER
from backtesting.reference_tables import INDEX_MEMBERSHIP
from backtesting.us_universe import USUniverse

from qe.data import universe as qu
from qe.data.pinned_build import PinnedBuildError

RETRIEVED = datetime(2026, 12, 21, 12, 0, tzinfo=UTC)
APPROVED = {"trust_state": "PROMOTED", "backtest_eligible": True, "approved_by": "Test Operator"}
REFERENCE_ONLY = {"trust_state": "PROMOTED", "backtest_eligible": False, "approved_by": "Test Operator"}
REHEARSAL = {"trust_state": "PROMOTED", "backtest_eligible": True, "approved_by": REHEARSAL_APPROVER}


def _i(instrument: str, symbol: str, *, basis: str = "ISIN", precision: str = "DAY", start: date | None = None,
       end: date | None = None, listing: date | None = None, evidence: str | None = None) -> dict:
    row = dict.fromkeys(c.name for c in im.COLUMNS_V2)
    return row | {"instrument_id": instrument, "id_basis": basis, "venue": "US", "market": "US", "segment": "EQ",
                  "symbol": symbol, "symbol_resolution": "EXACT", "valid_from": start, "valid_to": end,
                  "validity_precision": precision, "listing_date": listing,
                  "provider_symbols": json.dumps({"fmp": symbol}),
                  "sources": json.dumps({"validity_from": evidence} if evidence else {}), "lake_dirs": "{}",
                  "schema_version": im.US_EXTENSION_SCHEMA_VERSION}


INSTRUMENTS = [
    _i("US0378331005@NASDAQ", "AAPL", start=date(1980, 12, 12)),
    _i("US:GONE@undated", "GONE", basis="SYMBOL", precision="NONE"),
    _i("RET_ID", "RET", precision="YEAR", start=date(1990, 1, 1)),
    _i("US:NEWCO@1999-01-04", "NEWCO", basis="SYMBOL", start=date(1999, 1, 4), end=date(2005, 6, 3)),
    _i("US5949181045@NYSE", "NEWCO", start=date(2015, 6, 1)),
    _i("FOX_CORP", "FOXA", start=date(2019, 3, 19)),
    _i("BALL_CORP", "BALL", start=date(2022, 5, 10), listing=date(1990, 1, 2), evidence=qu.RENAMED_IN),
]


def _m(symbol: str, start: date, end: date | None, instrument: str | None, *, known: bool = True) -> dict:
    reason = "added: x" if known else f"{cr.START_UNKNOWN_PREFIX} (start unknown) | removed: y"
    return {"index_id": "SP500", "instrument_id": instrument, "member_symbol_raw": symbol, "effective_from": start,
            "effective_to": end, "announced_date": None, "change_reason": reason, "provider": "fmp",
            "provider_dataset": cr.SP500_HISTORY, "raw_ref": "quarantine/x#" + "ab" * 32, "retrieved_at": RETRIEVED,
            "schema_version": 1}


MEMBERS = [
    _m("AAPL", date(1982, 11, 18), None, "US0378331005@NASDAQ"),
    _m("GONE", date(1957, 3, 4), date(2004, 6, 30), "US:GONE@undated", known=False),  # delisted, start unknown
    _m("RET", date(1990, 1, 2), date(1995, 2, 28), "RET_ID"),  # leaves and returns
    _m("RET", date(2001, 7, 1), None, "RET_ID"),
    _m("OLD", date(1960, 1, 4), date(1999, 12, 31), None),  # never mapped
    _m("NEWCO", date(1999, 1, 4), date(2005, 6, 1), "US:NEWCO@1999-01-04"),  # one ticker, two companies
    _m("NEWCO", date(2016, 1, 4), None, "US5949181045@NYSE"),
    _m("FOXA", date(2004, 12, 17), None, "FOX_CORP"),  # the log's ticker, today's holder listed 2019
    _m("BALL", date(1984, 10, 4), None, "BALL_CORP"),  # renamed INTO the ticker in 2022
]


def instruments_build(data_root: Path, rows=INSTRUMENTS, *, build_id: str = "inst0000000000a1",
                      preview: bool = False, references: dict | None = None) -> tuple[str, str]:
    source = {"kind": "us_extension", "preview": preview, "base_build": "base", "lake_roots": ["lake"]}
    if references is not None:
        source["references"] = references

    def meta_for(files):
        return {"build_id": build_id, "kind": "reference_table", "lake": im.LAKE, "table": im.TABLE,
                "schema_version": im.US_EXTENSION_SCHEMA_VERSION, "builder_version": im.BUILDER_VERSION,
                "preview": preview, "columns": [{"name": c.name, "type": c.type, "nullable": c.nullable}
                                                for c in im.COLUMNS_V2],
                "source": source,
                "rows": len(rows), "files": files, "created_utc": "2026-12-22T00:00:00+00:00"}

    promote.commit_build(im.table_root(data_root), build_id, lambda tmp: promote.write_parquet_files(
        im.COLUMNS_V2, {im.DATA_FILE: list(rows)}, tmp, metadata={
            "schema_version": str(im.US_EXTENSION_SCHEMA_VERSION), "table": im.TABLE,
            "builder_version": im.BUILDER_VERSION, "build_id": build_id}), meta_for)
    return build_id, im.snapshot(data_root, build_id)["snapshot_id"]


def membership_build(data_root: Path, mapped_with: str, rows=MEMBERS, *, approval=APPROVED,
                     preview: bool = False) -> tuple[str, str]:
    curator = cr.membership_curator(InstrumentResolver.from_rows([], build_id=mapped_with))
    ingest = "quarantine/fmp/dataset=sp500_constituent_history/ingest_date=2026-12-21"
    fingerprint = f"{mapped_with}:{len(rows)}:{approval}:{preview}"
    build_id = promote.build_id_for(curator, provider="fmp", content_fingerprint=fingerprint)

    def meta_for(files):
        meta = {"build_id": build_id, "provider": "fmp", "dataset": cr.SP500_HISTORY, "lake": curator.lake,
                "table": curator.table, "schema_version": curator.schema_version, "curator_version": curator.version,
                "source": {"ingest": ingest, "content_fingerprint": fingerprint, "responses": 1},
                "gate": {"report": f"{ingest}/_gate_report.json", "report_sha256": "0" * 64, "verdict": "PASS"},
                "approval": approval and {"eligibility_note": "test", "approved_on": "2026-12-22", **approval},
                "rows": len(rows), "files": files, "created_utc": "2026-12-22T00:00:00+00:00"}
        return meta | ({"preview": True, "approval": None} if preview else {})

    promote.commit_build(promote.table_dir(data_root, curator), build_id,
                         lambda tmp: promote._write_tables(curator, {"part-0.parquet": list(rows)}, tmp,
                                                           build_id=build_id), meta_for)
    if preview:  # snapshot_build reads the approval's trust; a preview has none, so pin it directly
        from qe.data.snapshot import create_snapshot

        build_dir = promote.table_dir(data_root, curator) / f"build={build_id}"
        manifest = create_snapshot(data_root / "lake", [build_dir / "part-0.parquet", build_dir / promote.BUILD_META],
                                   {"kind": "provider_build", "dataset": cr.SP500_HISTORY, "table": curator.table,
                                    "build_id": build_id, "schema_version": 1, "trust_state": None,
                                    "backtest_eligible": None})
        return build_id, manifest["snapshot_id"]
    return build_id, promote.snapshot_build(data_root=data_root, curator=curator, build_id=build_id)["snapshot_id"]


@pytest.fixture
def pinned(tmp_path):
    data_root = tmp_path / "data"
    inst_build, inst_snap = instruments_build(data_root)
    mem_build, mem_snap = membership_build(data_root, inst_build)
    return data_root, inst_build, inst_snap, mem_build, mem_snap


def _universe(pinned, **kwargs) -> qu.IndexUniverse:
    data_root, _, inst_snap, _, mem_snap = pinned
    return qu.IndexUniverse(data_root / "lake", membership_snapshot=mem_snap, instruments_snapshot=inst_snap, **kwargs)


# ── members ──────────────────────────────────────────────────────────────────
def test_members_on_a_date_include_delisted_names_and_unknown_starts(pinned):
    universe = _universe(pinned)
    on = universe.members_on(date(1999, 6, 30), include_unknown_start=True)
    assert on.include_unknown_start is True
    assert [(m.symbol_raw, m.instrument_id, m.start_known) for m in on.members] == [
        ("AAPL", "US0378331005@NASDAQ", True), ("BALL", "BALL_CORP", True), ("GONE", "US:GONE@undated", False),
        ("NEWCO", "US:NEWCO@1999-01-04", True), ("OLD", None, True)]
    assert on.ids == {"US0378331005@NASDAQ": "AAPL", "BALL_CORP": "BALL", "US:GONE@undated": "GONE",
                      "US:NEWCO@1999-01-04": "NEWCO"}
    assert universe.instrument_ids(date(1999, 6, 30), include_unknown_start=True) == dict(on.ids)
    assert on.start_unknown == 1
    assert [m.symbol_raw for m in universe.members(date(1999, 6, 30), include_unknown_start=False)] == [
        "AAPL", "BALL", "NEWCO", "OLD"]
    assert [m.symbol_raw for m in universe.members(date(1998, 1, 2), include_unknown_start=True)] == [
        "AAPL", "BALL", "GONE", "OLD"]  # RET away
    assert universe.members(date(1999, 6, 30), include_unknown_start=True)[0].symbol == "AAPL"  # the row's own symbol


def test_the_unknown_start_choice_is_required_and_recorded(pinned):
    # counting a spell from the start of the source history before it is proven is a lookahead /
    # survivorship bias, leaving it out undercounts: neither is a silent default
    universe = _universe(pinned)
    day = date(1999, 6, 30)
    for call in (lambda: universe.members(day), lambda: universe.members_on(day), lambda: universe.instrument_ids(day),
                 lambda: universe.coverage_on(day)):
        with pytest.raises(TypeError, match="include_unknown_start"):
            call()
    with pytest.raises(qu.UniverseError, match="True or False"):
        universe.members(day, include_unknown_start=1)
    assert universe.provenance()["include_unknown_start"] == []
    without = universe.members_on(day, include_unknown_start=False)
    assert without.include_unknown_start is False and without.start_unknown == 0
    assert universe.coverage_on(day, include_unknown_start=False)["include_unknown_start"] is False
    assert universe.provenance()["include_unknown_start"] == [False]
    universe.coverage_on(day, include_unknown_start=True)
    assert universe.provenance()["include_unknown_start"] == [False, True]


def test_a_ticker_reused_across_two_holders(pinned):
    universe = _universe(pinned)

    def newco(day):
        return [(m.symbol_raw, m.instrument_id) for m in universe.members(day, include_unknown_start=True)
                if m.symbol_raw == "NEWCO"]

    assert newco(date(2004, 6, 30)) == [("NEWCO", "US:NEWCO@1999-01-04")]  # the company delisted in 2005
    assert newco(date(2010, 6, 30)) == []
    assert newco(date(2020, 6, 30)) == [("NEWCO", "US5949181045@NYSE")]  # today's NEWCO, another company
    # FOXA: the log says "added 2004"; the pinned id's row starts 2019, so before that it is withheld
    fox_2010 = next(m for m in universe.members(date(2010, 6, 30), include_unknown_start=True)
                    if m.symbol_raw == "FOXA")
    assert (fox_2010.instrument_id, fox_2010.withheld_id, fox_2010.symbol) == (None, "FOX_CORP", None)
    fox_2020 = next(m for m in universe.members(date(2020, 6, 30), include_unknown_start=True)
                    if m.symbol_raw == "FOXA")
    assert (fox_2020.instrument_id, fox_2020.withheld_id) == ("FOX_CORP", None)
    # BALL renamed into its ticker in 2022; checked from its listing date (1990) instead
    ball = {d: next(m for m in universe.members(d, include_unknown_start=True) if m.symbol_raw == "BALL")
            for d in (date(1985, 6, 28), date(2005, 6, 30))}
    assert ball[date(1985, 6, 28)].withheld_id == "BALL_CORP" and ball[date(2005, 6, 30)].instrument_id == "BALL_CORP"


def test_unmapped_members_are_counted_never_dropped(pinned):
    universe = _universe(pinned)
    on = universe.members_on(date(1999, 6, 30), include_unknown_start=True)
    assert (len(on.members), on.mapped, on.unmapped, on.withheld) == (5, 4, 1, 0)
    assert "OLD" in [m.symbol_raw for m in on.members] and "OLD" not in on.ids.values()
    later = universe.members_on(date(2010, 6, 30), include_unknown_start=True)  # FOXA withheld: unmapped too
    assert (len(later.members), later.mapped, later.unmapped, later.withheld) == (4, 3, 1, 1)
    assert universe.coverage_on(date(2010, 6, 30), include_unknown_start=True)["without_instrument_id"] == 1


# ── pinning and eligibility ──────────────────────────────────────────────────
def test_membership_mapped_with_another_instruments_build_is_refused(pinned, tmp_path):
    data_root, inst_build, inst_snap, _, _ = pinned
    other_build, other_snap = instruments_build(data_root, build_id="inst0000000000b2")
    _, mapped_with_other = membership_build(data_root, other_build)
    with pytest.raises(qu.UniverseError, match=f"was mapped with instruments build {other_build}, not the pinned "
                                               f"{inst_build}"):
        qu.IndexUniverse(data_root / "lake", membership_snapshot=mapped_with_other, instruments_snapshot=inst_snap)
    assert qu.IndexUniverse(data_root / "lake", membership_snapshot=mapped_with_other,
                            instruments_snapshot=other_snap).members(date(2020, 6, 30),
                                                                     include_unknown_start=True)
    with pytest.raises(qu.UniverseError, match="pin both"):
        qu.IndexUniverse(data_root / "lake", membership_snapshot=mapped_with_other, instruments_snapshot="")
    with pytest.raises(qu.UniverseError, match="not a build of reference/instruments"):  # snapshots swapped
        qu.IndexUniverse(data_root / "lake", membership_snapshot=mapped_with_other, instruments_snapshot=mapped_with_other)


def test_ids_missing_from_the_pinned_instruments_build_are_refused(tmp_path):
    data_root = tmp_path / "data"
    inst_build, inst_snap = instruments_build(data_root, INSTRUMENTS[:1])
    _, mem_snap = membership_build(data_root, inst_build)
    with pytest.raises(qu.UniverseError, match="does not hold"):
        qu.IndexUniverse(data_root / "lake", membership_snapshot=mem_snap, instruments_snapshot=inst_snap)


def test_eligibility_opt_ins_and_previews(tmp_path):
    data_root = tmp_path / "data"
    inst_build, inst_snap = instruments_build(data_root)
    _, reference_only = membership_build(data_root, inst_build, approval=REFERENCE_ONLY)
    with pytest.raises(qu.UniverseError, match="not backtest-eligible"):
        qu.IndexUniverse(data_root / "lake", membership_snapshot=reference_only, instruments_snapshot=inst_snap)
    opted = qu.IndexUniverse(data_root / "lake", membership_snapshot=reference_only, instruments_snapshot=inst_snap,
                             opt_in=qu.UniverseOptIn(research_only=True, reason="dress rehearsal"))
    prov = opted.provenance()
    assert prov["opt_in"] == {"research_only": True, "allow_preview": False, "reason": "dress rehearsal"}
    assert prov["membership"]["backtest_eligible"] is False and prov["instruments"]["build_id"] == inst_build
    with pytest.raises(qu.UniverseError, match="reason"):
        qu.UniverseOptIn(research_only=True)
    _, preview = membership_build(data_root, inst_build, preview=True)
    with pytest.raises(qu.UniverseError, match="preview"):
        qu.IndexUniverse(data_root / "lake", membership_snapshot=preview, instruments_snapshot=inst_snap,
                         opt_in=qu.UniverseOptIn(research_only=True, reason="x"))
    assert qu.IndexUniverse(data_root / "lake", membership_snapshot=preview, instruments_snapshot=inst_snap,
                            opt_in=qu.UniverseOptIn(allow_preview=True, reason="scratch preview"))
    pv_build, pv_inst = instruments_build(data_root, build_id="inst00000000pv01", preview=True)
    _, mem_pv = membership_build(data_root, pv_build)
    with pytest.raises(qu.UniverseError, match="preview built from unapproved data"):
        qu.IndexUniverse(data_root / "lake", membership_snapshot=mem_pv, instruments_snapshot=pv_inst)


def test_a_dress_rehearsal_membership_build_is_treated_as_a_preview(tmp_path):
    data_root = tmp_path / "data"
    inst_build, inst_snap = instruments_build(data_root)
    _, rehearsal = membership_build(data_root, inst_build, approval=REHEARSAL)
    # trust PROMOTED and backtest_eligible True, but "approved" by the rehearsal marker: not a person
    for opt_in in (None, qu.UniverseOptIn(research_only=True, reason="research")):
        with pytest.raises(qu.UniverseError, match="dress rehearsal"):
            qu.IndexUniverse(data_root / "lake", membership_snapshot=rehearsal, instruments_snapshot=inst_snap,
                             opt_in=opt_in)
    opted = qu.IndexUniverse(data_root / "lake", membership_snapshot=rehearsal, instruments_snapshot=inst_snap,
                             opt_in=qu.UniverseOptIn(allow_preview=True, reason="rehearsal smoke test"))
    prov = opted.provenance()
    assert prov["membership"]["rehearsal"] is True and prov["membership"]["preview"] is False
    assert prov["opt_in"] == {"research_only": False, "allow_preview": True, "reason": "rehearsal smoke test"}
    assert qu.REHEARSAL_APPROVER == REHEARSAL_APPROVER  # the copy in qe matches the registry's


@pytest.mark.parametrize("evidence, why", [
    ({"build_id": "mem0", "preview": False, "approval": {"approved_by": REHEARSAL_APPROVER}}, "dress rehearsal"),
    ({"build_id": "mem0", "preview": True, "approval": None}, "preview"),
    ({"build_id": "mem0", "preview": False, "approval": None}, "no approval"),
])
def test_instruments_built_from_unapproved_evidence_need_the_preview_opt_in(tmp_path, evidence, why):
    data_root = tmp_path / "data"
    approved = {"build_id": "cur0", "preview": False, "approval": {"approved_by": "Test Operator"}}
    inst_build, inst_snap = instruments_build(data_root, references={"current": approved, "membership": evidence})
    _, mem_snap = membership_build(data_root, inst_build)
    named = f"references.membership (build mem0: {why})"
    with pytest.raises(qu.UniverseError, match=re.escape(f"evidence no person approved: {named}")):
        qu.IndexUniverse(data_root / "lake", membership_snapshot=mem_snap, instruments_snapshot=inst_snap,
                         opt_in=qu.UniverseOptIn(research_only=True, reason="research"))
    opted = qu.IndexUniverse(data_root / "lake", membership_snapshot=mem_snap, instruments_snapshot=inst_snap,
                             opt_in=qu.UniverseOptIn(allow_preview=True, reason="rehearsal evidence"))
    assert opted.provenance()["instruments"]["unapproved_evidence"] == [named]


def test_instruments_built_from_approved_evidence_need_no_opt_in(tmp_path):
    data_root = tmp_path / "data"
    approved = {"build_id": "cur0", "preview": False, "approval": {"approved_by": "Test Operator"}}
    inst_build, inst_snap = instruments_build(data_root, references={"current": approved})
    _, mem_snap = membership_build(data_root, inst_build)
    universe = qu.IndexUniverse(data_root / "lake", membership_snapshot=mem_snap, instruments_snapshot=inst_snap)
    assert universe.provenance()["instruments"]["unapproved_evidence"] == []


def test_a_tampered_file_fails(pinned):
    data_root, _, _, mem_build, _ = pinned
    part = next((data_root / "lake").rglob(f"build={mem_build}/part-0.parquet"))
    part.write_bytes(part.read_bytes() + b"x")
    with pytest.raises(PinnedBuildError, match="no longer matches"):
        _universe(pinned)


# ── parity with the research universe ────────────────────────────────────────
def test_declared_columns_match_the_research_side():
    assert qu.MEMBERSHIP_COLUMNS == INDEX_MEMBERSHIP.column_names()
    assert qu.INSTRUMENT_COLUMNS == im.COLUMN_NAMES
    assert qu.INSTRUMENTS_SCHEMA_VERSIONS == im.readable_schema_versions()
    assert (qu.START_UNKNOWN_PREFIX, qu.INDEX_ID, qu.MEMBERSHIP_TABLE) == (
        cr.START_UNKNOWN_PREFIX, cr.INDEX_ID, cr.MEMBERSHIP_TABLE)


def test_parity_with_the_research_universe(pinned):
    data_root, inst_build, _, mem_build, _ = pinned
    ours = _universe(pinned)
    theirs = USUniverse.from_lake(data_root, membership_build=mem_build, instruments_build=inst_build)
    for day in (date(1957, 3, 4), date(1985, 6, 28), date(1993, 6, 30), date(1999, 6, 30), date(2004, 6, 30),
                date(2004, 12, 31), date(2010, 6, 30), date(2020, 6, 30), date(2026, 12, 21)):
        for unknown in (True, False):
            a = [(m.symbol_raw, m.instrument_id, m.effective_from, m.effective_to, m.start_known, m.withheld_id)
                 for m in ours.members(day, include_unknown_start=unknown)]
            b = [(m.symbol_raw, m.instrument_id, m.effective_from, m.effective_to, m.start_known, m.withheld_id)
                 for m in theirs.members(day, include_unknown_start=unknown)]
            assert a == b, day
            assert ours.coverage_on(day, include_unknown_start=unknown) == theirs.coverage_on(
                day, include_unknown_start=unknown)
