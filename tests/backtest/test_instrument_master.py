"""Tests for the instrument master built from our own evidence (ADR-049, story E08-S1),
and for its enrichment from FMP profiles (story E12-S1).

Acceptance, E08-S1 (docs/fmp/14-implementation-roadmap.md §4):
    * every `symbol=` directory in both NSE roots and the US lake has a row
    * a report gives counts with and without ISIN
    * no lake file is modified
Required tests: builder on a small synthetic tree · duplicate-key failure · schema-version check.

Acceptance, E12-S1 (second half of this file):
    * the share of NSE lake symbols with an ISIN rises and is reported before and after
    * zero rows where an FMP value replaced an NSE-master value
Required tests: matching rules on fixtures including a renamed symbol and a conflicting ISIN.

Offline — a synthetic lake tree in a temp directory. The lake "files" here are empty
placeholders: the builder reads directory names only and must never open them.

Run:  python -m pytest tests/backtest/test_instrument_master.py -q
"""

from __future__ import annotations

import csv
from datetime import UTC, date, datetime
import gzip
import hashlib
import io
import json
from pathlib import Path
import subprocess
import sys

import pytest

_REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_REPO / "services"))
sys.path.insert(0, str(_REPO / "scripts" / "backtest"))

from backtesting import instrument_enrichment as enr  # noqa: E402
from backtesting import instrument_master as im  # noqa: E402
from backtesting.providers.base import FetchRequest  # noqa: E402
from backtesting.providers.fmp.curators import PROFILES, PROFILES_FILE  # noqa: E402
from backtesting.providers.promote import (  # noqa: E402
    BUILD_META,
    commit_build,
    table_dir,
    write_parquet_files,
)
from backtesting.providers.registry import PromotionRefused  # noqa: E402
import build_instrument_master as cli  # noqa: E402

HEADER = "SYMBOL,NAME OF COMPANY, SERIES, DATE OF LISTING, PAID UP VALUE, MARKET LOT, ISIN NUMBER, FACE VALUE"
MASTER = [
    "RELIANCE,Reliance Industries Limited,EQ,29-NOV-1995,10,1,INE002A01018,10",
    "M&M,Mahindra & Mahindra Limited,EQ,03-JAN-1996,5,1,INE101A01026,5",
    "INFY,Infosys Limited,EQ,08-FEB-1995,5,1,INE009A01021,5",
    "NOLAKE,Listed But No Bars Limited,BE,01-JAN-2020,10,1,INE040A01034,10",
]
LEGACY, V2 = "lake", "lake_v2/nse-cal-v1"


def _symbol(data: Path, root: str, market: str, segment: str, name: str, years, interval: str = "1d") -> None:
    for year in years:
        folder = data / root / "ohlcv" / f"market={market}" / f"segment={segment}" / f"symbol={name}" \
            / f"interval={interval}" / f"year={year}"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "part-0.parquet").write_bytes(b"")  # never opened by the builder


def _master(data: Path, lines=MASTER) -> None:
    path = data / im.NSE_MASTER_REL
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join([HEADER, *lines]) + "\n", encoding="utf-8")


@pytest.fixture
def data(tmp_path) -> Path:
    data = tmp_path / "data"
    _master(data)
    (data / im.US_UNIVERSE_REL).write_text(json.dumps({"symbols": {"SPY": {"type": "etf"}}}))
    # legacy NSE root: "&" written as "_"
    _symbol(data, LEGACY, "NSE", "EQ", "RELIANCE", range(2016, 2027))
    _symbol(data, LEGACY, "NSE", "EQ", "RELIANCE", [2025, 2026], interval="5m")
    _symbol(data, LEGACY, "NSE", "EQ", "M_M", range(2016, 2027))
    _symbol(data, LEGACY, "NSE", "EQ", "DEADCO", [2016, 2017, 2018])  # delisted: not in the master
    _symbol(data, LEGACY, "NSE", "EQ", "GAPCO", [2016, 2017, 2021, 2022])  # not contiguous
    _symbol(data, LEGACY, "NSE", "EQ", "ALSTOMT_D", [2016, 2017])  # "&" form confirmed nowhere
    _symbol(data, LEGACY, "NSE", "EQ", "NEWETF", [2025, 2026])  # trading now, not in the equity master
    _symbol(data, LEGACY, "NSE", "INDICES", "NIFTY50", range(2020, 2026))
    # corrected NSE root: real symbols, later start
    _symbol(data, V2, "NSE", "EQ", "RELIANCE", range(2019, 2027))
    _symbol(data, V2, "NSE", "EQ", "M&M", range(2019, 2027))
    _symbol(data, V2, "NSE", "EQ", "INFY", range(2019, 2027))  # only in the corrected root
    # US lake
    _symbol(data, LEGACY, "US", "EQ", "AAPL", range(2005, 2027))
    _symbol(data, LEGACY, "US", "EQ", "SPY", range(2005, 2027))
    (data / LEGACY / "ohlcv" / ".DS_Store").write_bytes(b"x")
    return data


def _tree(root: Path) -> dict[str, str]:
    return {str(p.relative_to(root)): (hashlib.sha256(p.read_bytes()).hexdigest() if p.is_file() else "<dir>")
            for p in sorted(root.rglob("*"))}


def _rows(data: Path) -> dict[tuple[str, str, str], dict]:
    return {(r["market"], r["segment"], r["symbol"]): r for r in im.plan(data).rows}


# ── the table ────────────────────────────────────────────────────────────────
def test_every_symbol_directory_in_all_roots_has_exactly_one_row(data):
    inputs = im.read_inputs(data)
    rows, covered = im.build_rows(inputs)
    assert len(inputs.dirs) == 12 and len(covered) == 12  # 7 legacy NSE + 3 corrected NSE + 2 US
    ids = {r["instrument_id"] for r in rows}
    assert len(ids) == len(rows) == 10 and set(covered.values()) == ids
    assert {(r["market"], r["segment"]) for r in rows} == {("NSE", "EQ"), ("NSE", "INDICES"), ("US", "EQ")}
    report = im.plan(data).report
    assert (report["symbol_dirs_total"], report["symbol_dirs_with_row"], report["symbol_dirs_without_row"]) == (12, 12, [])


def test_isin_comes_from_the_master_and_its_absence_is_explicit(data):
    rows = _rows(data)
    rel = rows[("NSE", "EQ", "RELIANCE")]
    assert (rel["instrument_id"], rel["id_basis"], rel["isin"], rel["country"]) == ("INE002A01018@NSE", "ISIN", "INE002A01018", "IN")
    assert (rel["name"], rel["asset_type"], rel["listing_date"], rel["currency"]) == \
        ("Reliance Industries Limited", "EQUITY", date(1995, 11, 29), "INR")
    assert json.loads(rel["sources"])["identity"] == "nse_equity_master"
    dead = rows[("NSE", "EQ", "DEADCO")]
    assert (dead["instrument_id"], dead["id_basis"], dead["isin"], dead["name"], dead["asset_type"]) == \
        ("NSE:DEADCO@2016", "SYMBOL", None, None, None)
    assert json.loads(dead["sources"])["identity"] == "lake_directory_names"
    for row in rows.values():  # nothing we have no source for is invented
        assert (row["sector"], row["industry"], row["classification_asof"], row["delisting_date"]) == (None, None, None, None)
        assert row["schema_version"] == im.SCHEMA_VERSION and row["validity_precision"] == "YEAR"


def test_validity_is_first_to_last_lake_year_and_open_ended_only_when_current(data):
    rows = _rows(data)
    rel = rows[("NSE", "EQ", "RELIANCE")]  # legacy 2016-2026, corrected 2019-2026, plus a 5m interval
    assert (rel["valid_from"], rel["valid_to"], rel["first_lake_year"], rel["last_lake_year"]) == (date(2016, 1, 1), None, 2016, 2026)
    assert json.loads(rel["lake_dirs"]) == {
        "lake": {"dir": "RELIANCE", "years": list(range(2016, 2027)), "intervals": ["1d", "5m"]},
        "lake_v2/nse-cal-v1": {"dir": "RELIANCE", "years": list(range(2019, 2027)), "intervals": ["1d"]}}
    dead = rows[("NSE", "EQ", "DEADCO")]
    assert (dead["valid_from"], dead["valid_to"], dead["has_year_gap"]) == (date(2016, 1, 1), date(2018, 12, 31), False)
    assert rows[("NSE", "EQ", "GAPCO")]["has_year_gap"] is True
    assert rows[("NSE", "EQ", "INFY")]["valid_from"] == date(2019, 1, 1)
    index = rows[("NSE", "INDICES", "NIFTY50")]  # the lake's index bars stop in 2025
    assert (index["asset_type"], index["valid_to"], index["currency"], index["instrument_id"]) == \
        ("INDEX", date(2025, 12, 31), None, "NSE:NIFTY50@2020")


def test_legacy_directory_names_are_mapped_back_only_when_confirmed(data):
    rows = _rows(data)
    assert ("NSE", "EQ", "M_M") not in rows
    mm = rows[("NSE", "EQ", "M&M")]  # one row for both directories, with the master's ISIN
    assert (mm["isin"], mm["symbol_resolution"], mm["valid_from"]) == ("INE101A01026", "LEGACY_DIR_CONFIRMED", date(2016, 1, 1))
    assert {root: v["dir"] for root, v in json.loads(mm["lake_dirs"]).items()} == {"lake": "M_M", "lake_v2/nse-cal-v1": "M&M"}
    alstom = rows[("NSE", "EQ", "ALSTOMT_D")]  # nothing confirms the "&" form: name kept, row flagged
    assert (alstom["symbol_resolution"], alstom["isin"]) == ("LEGACY_DIR_UNRESOLVED", None)
    report = im.plan(data).report
    assert report["legacy_dir_names_confirmed"] == ["M_M -> M&M"]
    assert report["legacy_dir_names_unresolved"] == ["ALSTOMT_D"]
    known = {"A&B", "A/B"}
    assert im.resolve_symbol("A_B", known) == ("A_B", "LEGACY_DIR_UNRESOLVED")  # two candidates: no guess
    assert im.resolve_symbol("A_B", {"A/B"}) == ("A/B", "LEGACY_DIR_CONFIRMED")
    assert im.resolve_symbol("X_Y_Z", {"X&Y&Z"}) == ("X&Y&Z", "LEGACY_DIR_CONFIRMED")
    assert im.resolve_symbol("BAJAJ-AUTO", set()) == ("BAJAJ-AUTO", "EXACT")


def test_us_rows_use_only_what_our_own_files_say(data):
    rows = _rows(data)
    spy, aapl = rows[("US", "EQ", "SPY")], rows[("US", "EQ", "AAPL")]
    assert (spy["asset_type"], aapl["asset_type"]) == ("ETF", None)  # the universe file lists only SPY
    assert (aapl["instrument_id"], aapl["venue"], aapl["isin"], aapl["currency"], aapl["country"]) == \
        ("US:AAPL@2005", "US", None, "USD", None)
    assert aapl["provider_symbols"] == "{}" and rows[("NSE", "EQ", "INFY")]["provider_symbols"] == '{"nse": "INFY"}'


def test_report_counts_rows_with_and_without_isin(data):
    planned = im.plan(data)
    report = planned.report
    assert (report["rows_total"], report["rows_with_isin"], report["rows_without_isin"]) == (10, 3, 7)
    assert report["per_lake_root"]["lake | market=NSE | segment=EQ"] == {
        "symbol_dirs": 6, "with_row": 6, "with_isin": 2, "without_isin": 4}
    assert report["per_lake_root"]["lake_v2/nse-cal-v1 | market=NSE | segment=EQ"] == {
        "symbol_dirs": 3, "with_row": 3, "with_isin": 3, "without_isin": 0}
    assert report["per_table_slice"]["market=NSE | segment=EQ"]["without_isin"] == 4
    gap = report["nse_eq_without_isin"]
    assert (gap["count"], gap["still_in_latest_year"], gap["still_in_latest_year_sample"]) == (4, 1, ["NEWETF"])
    assert gap["ended_by_last_year"] == {"2017": 1, "2018": 1, "2022": 1}
    assert report["master_symbols_not_in_any_lake"] == ["NOLAKE"]
    assert (report["rows_with_year_gap"], report["us_rows_with_asset_type"], report["us_rows_without_asset_type"]) == (1, 1, 1)
    markdown = im.render_markdown(report, build_id=planned.build_id)
    assert "with a row: **12**; without: **0**" in markdown and "`M_M -> M&M`" in markdown
    assert im.render_markdown(im.plan(data).report, build_id=planned.build_id) == markdown  # deterministic


# ── inconsistent inputs fail closed ──────────────────────────────────────────
@pytest.mark.parametrize(("extra", "match"), [
    ("RELIANCE,Reliance Again Limited,EQ,01-JAN-2000,10,1,INE467B01029,10", "duplicate symbol 'RELIANCE'"),
    ("OTHER,Other Limited,EQ,01-JAN-2000,10,1,INE002A01018,10", "ISIN INE002A01018 is given for both"),
])
def test_duplicate_key_in_the_master_is_an_error(data, extra, match):
    _master(data, [*MASTER, extra])
    with pytest.raises(im.InstrumentMasterError, match=match):
        im.plan(data)


def test_two_directories_for_one_symbol_in_one_root_is_a_duplicate_key(data):
    _symbol(data, V2, "NSE", "EQ", "M_M", [2019])  # the corrected root already holds symbol=M&M
    with pytest.raises(im.InstrumentMasterError, match="duplicate key: lake_v2/nse-cal-v1 holds both"):
        im.plan(data)


def test_bad_isins_missing_inputs_and_empty_symbol_directories(data):
    assert im.isin_is_valid("INE002A01018") and im.isin_is_valid("US0378331005")
    assert not im.isin_is_valid("INE002A01019") and not im.isin_is_valid("ine002a01018") and not im.isin_is_valid("")
    _master(data, [*MASTER[1:], "RELIANCE,Reliance Industries Limited,EQ,29-NOV-1995,10,1,INE002A01019,10"])
    planned = im.plan(data)  # a wrong check digit is not trusted: no ISIN, and it is counted
    row = next(r for r in planned.rows if r["symbol"] == "RELIANCE")
    assert (row["isin"], row["id_basis"]) == (None, "SYMBOL")
    assert planned.report["invalid_isins_in_master"] == ["RELIANCE: INE002A01019"]

    (data / LEGACY / "ohlcv" / "market=NSE" / "segment=EQ" / "symbol=EMPTY" / "interval=1d").mkdir(parents=True)
    with pytest.raises(im.InstrumentMasterError, match="symbol=EMPTY has no year= directory"):
        im.plan(data)
    (data / im.NSE_MASTER_REL).unlink()
    with pytest.raises(im.InstrumentMasterError, match="no NSE equity master"):
        im.plan(data)
    with pytest.raises(im.InstrumentMasterError, match="has no ohlcv directory"):
        im.scan_lake_root(data, "lake_v9", [])


def test_unexpected_entries_are_ignored_and_reported_and_a_missing_universe_file_is_tolerated(data):
    (data / LEGACY / "ohlcv" / "market=NSE" / "segment=EQ" / "notes.txt").write_text("x")
    (data / im.US_UNIVERSE_REL).unlink()
    report = im.plan(data).report
    assert any("notes.txt" in o for o in report["oddities"]) and any("us_universe.json is missing" in o for o in report["oddities"])
    assert report["us_rows_with_asset_type"] == 0 and report["symbol_dirs_total"] == 12


# ── the build ────────────────────────────────────────────────────────────────
def test_build_writes_one_new_directory_and_modifies_no_lake_file(data):
    pytest.importorskip("pyarrow")
    snapshot = pytest.importorskip("qe.data.snapshot")
    lake = data / LEGACY
    old = sorted((lake / "ohlcv").rglob("part-0.parquet"))[:3]
    existing = snapshot.create_snapshot(lake, old, {"kind": "existing"})
    before = _tree(data)

    result = im.build(data)
    build_dir = Path(result["build_dir"])
    assert result["already_existed"] is False and result["rows"] == 10
    assert build_dir == data / "lake" / "reference" / "instruments" / f"build={result['build_id']}"
    after = _tree(data)
    assert {k: v for k, v in after.items() if k in before} == before  # nothing that existed changed
    added = set(after) - set(before)
    assert added == {"lake/reference", "lake/reference/instruments", f"lake/reference/instruments/build={result['build_id']}",
                     f"lake/reference/instruments/build={result['build_id']}/part-0.parquet",
                     f"lake/reference/instruments/build={result['build_id']}/_build.json"}
    assert snapshot.verify_snapshot(lake, snapshot.load_manifest(lake, existing["snapshot_id"])) == []

    table = im.read_instruments(build_dir)
    assert tuple(table.column_names) == im.COLUMN_NAMES and table.num_rows == 10
    assert sorted(table.column("instrument_id").to_pylist()) == sorted(r["instrument_id"] for r in im.plan(data).rows)
    meta = json.loads((build_dir / "_build.json").read_text())
    assert meta["coverage"]["rows_without_isin"] == 7 and meta["source"]["kind"] == "own_evidence"
    assert set(meta["source"]["inputs"]) == {im.NSE_MASTER_REL, im.US_UNIVERSE_REL}

    # the same inputs: the same build, and nothing written
    again = im.build(data)
    assert again["already_existed"] is True and again["build_id"] == result["build_id"] and _tree(data) == after
    # a new symbol in the lake: a NEW build beside the old one, which stays byte-identical
    _symbol(data, V2, "NSE", "EQ", "NEWCO", [2026])
    newer = im.build(data)
    assert newer["build_id"] != result["build_id"] and newer["rows"] == 11
    assert {k: v for k, v in _tree(data).items() if k in after} == after

    # snapshots: one per build, chosen explicitly when there are several
    with pytest.raises(im.InstrumentMasterError, match="say which one with --build"):
        im.snapshot(data)
    pinned = im.snapshot(data, result["build_id"])
    assert pinned["n_files"] == 2 and pinned["scope"]["table"] == "reference/instruments"
    assert snapshot.verify_snapshot(lake, snapshot.load_manifest(lake, pinned["snapshot_id"])) == []
    assert snapshot.verify_snapshot(lake, snapshot.load_manifest(lake, existing["snapshot_id"])) == []
    assert im.snapshot(data, result["build_id"])["snapshot_id"] == pinned["snapshot_id"]


def test_loader_checks_schema_version_columns_and_integrity(data, monkeypatch):
    pa = pytest.importorskip("pyarrow")
    import pyarrow.parquet as pq

    build_dir = Path(im.build(data)["build_dir"])
    monkeypatch.setattr(im, "SCHEMA_VERSION", 2)  # code that expects a newer schema refuses an older build
    with pytest.raises(im.InstrumentMasterError, match="schema_version '1', this code reads 2"):
        im.read_instruments(build_dir)
    monkeypatch.undo()
    assert im.read_instruments(build_dir).num_rows == 10

    def rewrite(table) -> None:  # replace the data file and make the build record agree with it
        target = build_dir / im.DATA_FILE
        pq.write_table(table, target)
        meta = json.loads((build_dir / "_build.json").read_text())
        meta["files"][0] |= {"size": target.stat().st_size, "sha256": hashlib.sha256(target.read_bytes()).hexdigest()}
        (build_dir / "_build.json").write_text(json.dumps(meta))

    original = pq.read_table(build_dir / im.DATA_FILE, partitioning=None)
    rewrite(original.append_column("surprise", pa.array([1] * original.num_rows)))
    with pytest.raises(im.InstrumentMasterError, match=r"unknown \['surprise'\]"):
        im.read_instruments(build_dir)
    rewrite(original.drop_columns(["isin"]))
    with pytest.raises(im.InstrumentMasterError, match=r"missing \['isin'\]"):
        im.read_instruments(build_dir)
    rewrite(original.replace_schema_metadata({"schema_version": "7"}))
    with pytest.raises(im.InstrumentMasterError, match="schema_version '7'"):
        im.read_instruments(build_dir)
    (build_dir / im.DATA_FILE).write_bytes(b"tampered")  # record no longer matches the file
    with pytest.raises(im.InstrumentMasterError, match="does not match its own record"):
        im.read_instruments(build_dir)
    with pytest.raises(PromotionRefused, match="left untouched"):
        im.build(data)
    with pytest.raises(im.InstrumentMasterError, match="will not be snapshotted"):
        im.snapshot(data)


# ── the operator command ─────────────────────────────────────────────────────
def test_cli_report_writes_nothing_in_the_data_folder_and_build_is_explicit(data, tmp_path, capsys):
    pytest.importorskip("pyarrow")
    pytest.importorskip("qe.data.snapshot")
    before = _tree(data)
    out = tmp_path / "evidence" / "coverage.md"
    assert cli.main(["report", "--data-root", str(data), "--out", str(out)]) == 0
    printed = capsys.readouterr().out
    assert "REPORT ONLY" in printed and "12 symbol= directories scanned, 12 with a row" in printed
    assert _tree(data) == before and "## Acceptance" in out.read_text()
    assert cli.main(["report", "--data-root", str(data), "--out", str(data / "inside.md")]) == 1
    assert _tree(data) == before
    assert cli.main(["snapshot", "--data-root", str(data)]) == 1  # nothing built yet
    assert "REFUSED" in capsys.readouterr().out

    assert cli.main(["build", "--data-root", str(data), "--snapshot"]) == 0
    printed = capsys.readouterr().out
    assert "(written)" in printed and "Snapshot       ds-" in printed
    assert cli.main(["build", "--data-root", str(data)]) == 0
    assert "already existed" in capsys.readouterr().out
    assert cli.main(["report", "--data-root", str(data), "--roots", "lake_v9"]) == 1


def test_planning_needs_only_the_standard_library(data):
    code = (
        f"import sys; sys.path.insert(0, r'{_REPO / 'services'}');"
        "from backtesting import instrument_master as im;"
        f"plan = im.plan(r'{data}'); assert plan.report['rows_total'] == 10;"
        "bad = sorted(m for m in ('pandas','numpy','pyarrow','qe') if m in sys.modules);"
        "print(bad); sys.exit(1 if bad else 0)"
    )
    out = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stdout + out.stderr


# ═════════════════════════════════════════════════════════════════════════════
# FMP enrichment (story E12-S1)
# ═════════════════════════════════════════════════════════════════════════════
UNENRICHED_BUILD_ID = "bf8cae84d1ea026a"  # plan(data) before E12-S1 existed
UNENRICHED_REPORT_SHA256 = "4fb739aa82a6795c8ae206398a9e71362178c1d600529fa482ac91103541f6e4"
RETRIEVED = datetime(2026, 12, 21, 22, 27, 48, tzinfo=UTC)
INGEST_REF = "quarantine/fmp/dataset=profile_bulk/ingest_date=2026-12-21"
RAW_REF = f"{INGEST_REF}#{'ab' * 32}"
EXTRA_MASTER = [
    "RENAMED,Renamed Now Limited,EQ,01-JAN-2010,10,1,INE062A01020,10",
    "CONFL,Conflict Limited,EQ,01-JAN-2011,10,1,INE467B01029,10",
    "BYSYM,By Symbol Limited,EQ,01-JAN-2012,10,1,INE030A01027,10",
]


def _p(symbol: str, isin: str | None = None, **fields) -> dict:
    """One row of lake/reference/fmp_profiles, in our column names."""
    unknown = set(fields) - {c.name for c in PROFILES.columns}
    assert not unknown, unknown
    return dict.fromkeys(c.name for c in PROFILES.columns) | {"fmp_symbol": symbol, "isin": isin, "isin_as_given": isin} | fields


FMP_PROFILES = [
    # NSE rows that have an ISIN from the master
    _p("RELIANCE.NS", "INE002A01018", exchange="NSE", company_name="Reliance Industries Ltd (FMP spelling)",
       sector="Energy", industry="Oil & Gas Refining & Marketing", ipo_date=date(2024, 12, 30), is_etf=True),
    _p("RELIANCE.BO", "INE002A01018", exchange="BSE", sector="Energy (BSE)"),
    _p("500325.BO", "INE002A01018", exchange="BSE"),
    _p("M&M.BO", "INE101A01026", exchange="BSE", sector="Consumer Cyclical", industry="Auto Manufacturers"),
    _p("OLDNAME.NS", "INE062A01020", exchange="NSE", sector="Financial Services"),  # our symbol is RENAMED
    _p("CONFL.NS", "INE090A01021", exchange="NSE", sector="Wrong Company", industry="Wrong"),  # another ISIN
    _p("BYSYM.NS", None, isin_as_given="INE030A01028", exchange="NSE", sector="Consumer Defensive",
       industry="Household Products"),
    # NSE rows without an ISIN
    _p("NEWETF.NS", "INF204KB14I2", exchange="NSE", company_name="New Nifty ETF", sector="Financial Services",
       industry="Asset Management", is_etf=True, is_fund=False),
    _p("NEWETF.BO", "INF204KB14I2", exchange="BSE"),
    _p("DEADCO.NS", "INE154A01025", exchange="NSE", sector="Reused Ticker"),  # ended in 2018
    _p("GAPOPEN.NS", "INE018A01030", exchange="NSE", sector="Reused Ticker"),  # years not contiguous
    _p("X_Y.NS", "INE397D01024", exchange="NSE", sector="Unconfirmed Symbol"),
    _p("COLLIDE.NS", "INE002A01018", exchange="NSE", sector="Collides"),  # RELIANCE's ISIN
    _p("TWINA.NS", "INE238A01034", exchange="NSE", sector="Twin"),
    _p("TWINB.NS", "INE238A01034", exchange="NSE", sector="Twin"),
    _p("NOISIN.NS", None, exchange="NSE", sector="No Isin"),
    _p("FOREIGN.NS", "US5949181045", exchange="NSE", sector="Foreign Isin"),
    _p("NIFTY50.NS", "INE585B01010", exchange="NSE", sector="An Index Is Never Touched"),
    # US rows
    _p("AAPL", "US0378331005", exchange="NASDAQ", company_name="Apple Inc.", country="US", sector="Technology",
       industry="Consumer Electronics", is_etf=False, is_fund=False),
    _p("SPY", "US78462F1030", exchange="AMEX", company_name="SPDR S&P 500 ETF Trust", is_etf=False, is_fund=False),
    _p("OTCX", "IE00B4BNMY34", exchange="OTC", sector="Not On An Accepted Exchange"),
    _p("OLDUS", "US0231351067", exchange="NYSE", sector="Reused Ticker"),  # ended in 2010
]


def _profiles_build(data: Path, profiles: list[dict], *, approval: dict | None = None) -> str:
    """A promoted build of lake/reference/fmp_profiles, laid out as promote writes one."""
    stamped = {"provider": "fmp", "provider_dataset": "profile_bulk", "raw_ref": RAW_REF, "retrieved_at": RETRIEVED,
               "schema_version": PROFILES.schema_version}
    rows = sorted((p | stamped for p in profiles), key=lambda r: r["fmp_symbol"])
    build_id = hashlib.sha256(json.dumps(rows, sort_keys=True, default=str).encode()).hexdigest()[:16]

    def meta_for(files: list[dict]) -> dict:
        return {"build_id": build_id, "provider": "fmp", "dataset": "profile_bulk", "lake": PROFILES.lake,
                "table": PROFILES.table, "schema_version": PROFILES.schema_version, "curator_version": PROFILES.version,
                "source": {"ingest": INGEST_REF, "content_fingerprint": "f" * 64, "responses": 1},
                "gate": {"report": f"{INGEST_REF}/_gate_report.json", "report_sha256": "a" * 64, "verdict": "PASS",
                         "warnings": 1},
                "approval": approval or {"trust_state": "PROMOTED", "backtest_eligible": True, "eligibility_note": "",
                                         "approved_by": "Test Operator", "approved_on": "2026-12-22"},
                "rows": len(rows), "files": files, "created_utc": f"2026-12-22T00:00:{len(profiles):02d}+00:00"}

    commit_build(table_dir(data, PROFILES), build_id,
                 lambda tmp: write_parquet_files(PROFILES.all_columns(), {PROFILES_FILE: rows}, tmp,
                                                 metadata={"schema_version": str(PROFILES.schema_version)}),
                 meta_for)
    return build_id


def _quarantine_ingest(data: Path, profiles: list[dict], day: str = "2026-12-21") -> Path:
    """An UNAPPROVED profile_bulk ingest in the quarantine area: one CSV part, as FMP names its fields."""
    theirs = {"fmp_symbol": "symbol", "isin_as_given": "isin", "company_name": "companyName", "exchange": "exchange",
              "country": "country", "sector": "sector", "industry": "industry", "is_etf": "isEtf", "is_fund": "isFund"}
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(theirs.values())
    for profile in profiles:
        cells = (profile[ours] for ours in theirs)
        writer.writerow(["" if c is None else str(c).lower() if isinstance(c, bool) else c for c in cells])
    body = out.getvalue().encode()
    request_hash = FetchRequest("profile_bulk", "profile-bulk", {"part": 0}).request_hash()
    ingest = data / "quarantine" / "fmp" / "dataset=profile_bulk" / f"ingest_date={day}"
    (ingest / "responses").mkdir(parents=True)
    (ingest / "responses" / f"{request_hash}.csv.gz").write_bytes(gzip.compress(body))
    (ingest / "_manifest.jsonl").write_text(json.dumps({
        "dataset": "profile_bulk", "path": "profile-bulk", "params": {"part": 0}, "request_hash": request_hash,
        "body_file": f"responses/{request_hash}.csv.gz", "sha256": hashlib.sha256(body).hexdigest(), "status": 200,
        "ts_utc": RETRIEVED.isoformat()}) + "\n")
    return ingest


def _grow(data: Path) -> None:
    """Add to the ``data`` tree the symbols the enrichment rules are tested on."""
    _master(data, [*MASTER, *EXTRA_MASTER])
    for name in ("RENAMED", "CONFL", "BYSYM"):
        _symbol(data, V2, "NSE", "EQ", name, range(2019, 2027))
    _symbol(data, LEGACY, "NSE", "EQ", "GAPOPEN", [2016, 2017, 2025, 2026])  # trading now, with a gap
    _symbol(data, LEGACY, "NSE", "EQ", "X_Y", [2025, 2026])  # trading now, legacy name unconfirmed
    _symbol(data, LEGACY, "NSE", "EQ", "COLLIDE", [2025, 2026])
    for name in ("TWINA", "TWINB", "NOISIN", "FOREIGN"):
        _symbol(data, LEGACY, "NSE", "EQ", name, [2026])
    _symbol(data, LEGACY, "US", "EQ", "OTCX", range(2005, 2027))
    _symbol(data, LEGACY, "US", "EQ", "NOFMP", range(2005, 2027))
    _symbol(data, LEGACY, "US", "EQ", "OLDUS", range(2005, 2011))


@pytest.fixture
def world(data) -> Path:
    """The ``data`` tree grown, plus one promoted build of the FMP profiles table."""
    pytest.importorskip("pyarrow")
    _grow(data)
    _profiles_build(data, FMP_PROFILES)
    return data


def _keyed(rows: list[dict]) -> dict[tuple[str, str, str], dict]:
    return {(r["market"], r["segment"], r["symbol"]): r for r in rows}


def _enriched(world: Path) -> tuple[dict, dict, dict]:
    """(rows from our own evidence, rows after enrichment, the enrichment section of the report)."""
    planned = im.plan(world, enrichment=enr.PromotedProfiles())
    return _keyed(im.plan(world).rows), _keyed(planned.rows), planned.report["enrichment"]


def _changed(own: dict, new: dict) -> set[str]:
    return {name for name in im.COLUMN_NAMES if own[name] != new[name]}


def test_without_enrichment_the_table_report_and_build_id_are_what_they_were_before_e12(data):
    planned = im.plan(data)
    assert planned.build_id == UNENRICHED_BUILD_ID and planned.enrichment is None and planned.preview is False
    assert "enrichment" not in planned.report
    markdown = im.render_markdown(planned.report, build_id=planned.build_id)
    assert hashlib.sha256(markdown.encode()).hexdigest() == UNENRICHED_REPORT_SHA256
    _profiles_build(data, FMP_PROFILES)  # a profiles build lying in the lake changes nothing unless it is asked for
    assert im.plan(data).build_id == UNENRICHED_BUILD_ID


def test_isin_match_takes_the_classification_and_records_the_bse_cross_listing(world):
    own, new, report = _enriched(world)
    key = ("NSE", "EQ", "RELIANCE")
    rel = new[key]
    assert _changed(own[key], rel) == {"sector", "industry", "classification_asof", "provider_symbols", "sources"}
    assert (rel["sector"], rel["industry"], rel["classification_asof"]) == \
        ("Energy", "Oil & Gas Refining & Marketing", date(2026, 12, 21))
    # two .NS profiles carry this ISIN (COLLIDE.NS too): ours is recorded. Two .BO: the first by name.
    assert json.loads(rel["provider_symbols"]) == {"nse": "RELIANCE", "fmp": "RELIANCE.NS", "fmp_bse": "500325.BO"}
    sources = json.loads(rel["sources"])
    assert sources == json.loads(own[key]["sources"]) | {
        "classification": "fmp_profile", "provider_symbols": "fmp_profile", "fmp_match": "isin", "fmp_raw_ref": RAW_REF}
    # FMP's name, listing date and asset type for it are ignored: the master's stay
    assert (rel["name"], rel["listing_date"], rel["asset_type"], rel["instrument_id"]) == \
        ("Reliance Industries Limited", date(1995, 11, 29), "EQUITY", "INE002A01018@NSE")
    mm = new[("NSE", "EQ", "M&M")]  # FMP has it on BSE only: the .BO profile is the classification source
    assert json.loads(mm["provider_symbols"]) == {"nse": "M&M", "fmp_bse": "M&M.BO"}
    assert (mm["sector"], mm["industry"], mm["isin"]) == ("Consumer Cyclical", "Auto Manufacturers", "INE101A01026")
    assert report["bse_cross_listings"] == 3  # RELIANCE, M&M and the newly identified NEWETF
    assert report["other_fmp_symbols_for_one_isin"] == {
        "nse": ["RELIANCE: RELIANCE.NS recorded, also COLLIDE.NS"], "bse": ["RELIANCE: 500325.BO recorded, also RELIANCE.BO"]}
    assert report["nse_rows_with_isin"] == {"matched_by_isin": 3, "matched_by_symbol": ["BYSYM"], "no_fmp_profile": 1}
    assert _changed(own[("NSE", "EQ", "INFY")], new[("NSE", "EQ", "INFY")]) == set()  # FMP has no profile for it


def test_renamed_symbol_matches_on_isin_keeps_our_symbol_and_is_reported(world):
    own, new, report = _enriched(world)
    key = ("NSE", "EQ", "RENAMED")
    row = new[key]
    assert _changed(own[key], row) == {"sector", "classification_asof", "provider_symbols", "sources"}
    assert (row["symbol"], row["isin"], row["instrument_id"], row["sector"], row["industry"]) == \
        ("RENAMED", "INE062A01020", "INE062A01020@NSE", "Financial Services", None)
    assert json.loads(row["provider_symbols"]) == {"nse": "RENAMED", "fmp": "OLDNAME.NS"}
    assert report["symbol_differs"] == ["RENAMED: FMP lists INE062A01020 as OLDNAME.NS"]


def test_conflicting_isin_is_reported_ours_is_kept_and_nothing_is_taken(world):
    own, new, report = _enriched(world)
    key = ("NSE", "EQ", "CONFL")
    assert new[key] == own[key]  # not one field, not even the provider symbol
    assert new[key]["isin"] == "INE467B01029" and new[key]["sector"] is None
    assert report["conflicts"] == ["CONFL: ours INE467B01029, FMP CONFL.NS says INE090A01021; ours kept, nothing taken"]


def test_symbol_match_without_an_fmp_isin_takes_the_classification_and_says_how_it_matched(world):
    own, new, _ = _enriched(world)
    key = ("NSE", "EQ", "BYSYM")
    row = new[key]
    assert _changed(own[key], row) == {"sector", "industry", "classification_asof", "provider_symbols", "sources"}
    assert (row["sector"], row["industry"], row["isin"]) == ("Consumer Defensive", "Household Products", "INE030A01027")
    assert json.loads(row["sources"])["fmp_match"] == "symbol"
    assert json.loads(row["provider_symbols"]) == {"nse": "BYSYM", "fmp": "BYSYM.NS"}


def test_open_ended_row_without_isin_receives_one_and_its_id_changes_on_the_record(world):
    own, new, report = _enriched(world)
    key = ("NSE", "EQ", "NEWETF")
    before, row = own[key], new[key]
    assert (before["instrument_id"], before["id_basis"], before["isin"], before["name"], before["asset_type"]) == \
        ("NSE:NEWETF@2025", "SYMBOL", None, None, None)
    assert _changed(before, row) == {"instrument_id", "id_basis", "isin", "country", "name", "asset_type", "sector",
                                     "industry", "classification_asof", "provider_symbols", "sources"}
    assert (row["instrument_id"], row["id_basis"], row["isin"], row["country"], row["venue"]) == \
        ("INF204KB14I2@NSE", "ISIN", "INF204KB14I2", "IN", "NSE")
    assert (row["name"], row["asset_type"], row["sector"], row["industry"]) == \
        ("New Nifty ETF", "ETF", "Financial Services", "Asset Management")
    assert json.loads(row["provider_symbols"]) == {"nse": "NEWETF", "fmp": "NEWETF.NS", "fmp_bse": "NEWETF.BO"}
    assert json.loads(row["sources"]) == json.loads(before["sources"]) | {
        "isin": "fmp_profile", "country": "fmp_profile", "name": "fmp_profile", "asset_type": "fmp_profile",
        "classification": "fmp_profile", "provider_symbols": "fmp_profile", "fmp_match": "symbol",
        "fmp_raw_ref": RAW_REF, "previous_instrument_id": "NSE:NEWETF@2025"}
    assert report["rows_received_isin"] == ["NSE EQ: NEWETF", "US: AAPL", "US: SPY"]
    assert report["isin_coverage"]["NSE EQ"] == {"rows": 17, "with_isin_before": 6, "with_isin_after": 7, "received_isin": 1}
    assert report["rows_with_classification"] == {"NSE EQ": 5, "US": 1}


def test_ended_gapped_unconfirmed_and_unusable_rows_get_nothing_and_are_counted_by_reason(world):
    own, new, report = _enriched(world)
    for symbol in ("DEADCO", "GAPCO", "GAPOPEN", "X_Y", "ALSTOMT_D", "NOISIN", "FOREIGN"):
        key = ("NSE", "EQ", symbol)
        assert new[key] == own[key], symbol  # FMP has a profile for most of these; the ticker may be another company's
        assert (new[key]["isin"], new[key]["sector"], new[key]["provider_symbols"]) == (None, None, json.dumps({"nse": symbol}))
    assert own[("NSE", "EQ", "GAPOPEN")]["valid_to"] is None and own[("NSE", "EQ", "GAPOPEN")]["has_year_gap"] is True
    assert own[("NSE", "EQ", "X_Y")]["symbol_resolution"] == "LEGACY_DIR_UNRESOLVED"
    assert report["not_filled"]["NSE EQ"] == {
        "ended": 1, "fmp_isin_missing_or_invalid": 1, "fmp_isin_not_indian": 1, "isin_collision": 3,
        "legacy_dir_unresolved": 1, "no_fmp_profile": 2, "year_gap": 1}
    index = ("NSE", "INDICES", "NIFTY50")  # FMP has NIFTY50.NS with an ISIN: an index row is out of scope
    assert new[index] == own[index]


def test_isin_collision_changes_neither_row_and_is_reported(world):
    own, new, report = _enriched(world)
    for symbol in ("COLLIDE", "TWINA", "TWINB"):
        assert new[("NSE", "EQ", symbol)] == own[("NSE", "EQ", symbol)], symbol
    assert new[("NSE", "EQ", "RELIANCE")]["isin"] == "INE002A01018"  # the holder keeps it and its own match
    assert report["isin_collisions"] == [
        "INE002A01018: wanted by NSE:COLLIDE (FMP COLLIDE.NS); already on NSE:RELIANCE; no row changed",
        "INE238A01034: wanted by NSE:TWINA (FMP TWINA.NS), NSE:TWINB (FMP TWINB.NS); on no row yet; no row changed"]
    assert len({r["instrument_id"] for r in new.values()}) == len(new) == 23


def test_us_match_sets_the_venue_and_an_unlisted_exchange_is_reported_not_used(world):
    own, new, report = _enriched(world)
    aapl = new[("US", "EQ", "AAPL")]
    assert _changed(own[("US", "EQ", "AAPL")], aapl) == {
        "instrument_id", "id_basis", "isin", "venue", "country", "name", "asset_type", "sector", "industry",
        "classification_asof", "provider_symbols", "sources"}
    assert (aapl["instrument_id"], aapl["id_basis"], aapl["isin"], aapl["venue"], aapl["country"]) == \
        ("US0378331005@NASDAQ", "ISIN", "US0378331005", "NASDAQ", "US")
    assert (aapl["name"], aapl["asset_type"], aapl["sector"], aapl["market"], aapl["symbol"]) == \
        ("Apple Inc.", "EQUITY", "Technology", "US", "AAPL")
    sources = json.loads(aapl["sources"])
    assert sources["previous_instrument_id"] == "US:AAPL@2005" and sources["venue"] == "fmp_profile"
    assert json.loads(aapl["provider_symbols"]) == {"fmp": "AAPL"}
    spy = new[("US", "EQ", "SPY")]  # our universe file says ETF, FMP's flags say otherwise: ours stays
    assert (spy["instrument_id"], spy["venue"], spy["asset_type"], spy["country"]) == ("US78462F1030@AMEX", "AMEX", "ETF", "US")
    assert json.loads(spy["sources"])["asset_type"] == "us_universe_file"
    assert (spy["sector"], spy["industry"], spy["classification_asof"]) == (None, None, None)  # FMP gave none: no date either
    assert "classification" not in json.loads(spy["sources"])
    assert report["asset_type_disagreements"] == ["SPY: ours ETF, FMP EQUITY; ours kept"]
    for symbol in ("OTCX", "NOFMP", "OLDUS"):
        assert new[("US", "EQ", symbol)] == own[("US", "EQ", symbol)], symbol
    assert new[("US", "EQ", "OTCX")]["venue"] == "US"
    assert report["us_without_usable_fmp_match"] == [
        "NOFMP: no_fmp_profile", "OLDUS: ended", "OTCX: exchange_not_accepted (OTC)"]
    assert report["not_filled"]["US"] == {"ended": 1, "exchange_not_accepted": 1, "no_fmp_profile": 1}
    assert report["isin_coverage"]["US"] == {"rows": 5, "with_isin_before": 0, "with_isin_after": 2, "received_isin": 2}


def test_table_rules_still_hold_after_enrichment(world):
    planned = im.plan(world, enrichment=enr.PromotedProfiles())
    report = planned.report
    assert (report["symbol_dirs_total"], report["symbol_dirs_with_row"], report["symbol_dirs_without_row"]) == (25, 25, [])
    assert (report["rows_total"], report["rows_with_isin"], report["rows_without_isin"]) == (23, 9, 14)
    assert len({r["instrument_id"] for r in planned.rows}) == 23
    for row in planned.rows:  # the id always follows from the row's own fields
        expected = f"{row['isin']}@{row['venue']}" if row["isin"] else f"{row['venue']}:{row['symbol']}@{row['first_lake_year']}"
        assert row["instrument_id"] == expected and row["id_basis"] == ("ISIN" if row["isin"] else "SYMBOL")
        assert (row["classification_asof"] is not None) == bool(row["sector"] or row["industry"])
    own = im.plan(world).rows
    assert [(r["market"], r["segment"], r["symbol"]) for r in own] == [(r["market"], r["segment"], r["symbol"]) for r in planned.rows]


def test_zero_master_values_are_replaced_and_a_forced_replacement_stops_plan_and_build(world, monkeypatch):
    own, new, report = _enriched(world)
    assert report["master_values_replaced"] == 0
    assert enr.master_values_replaced(list(own.values()), list(new.values())) == []
    for key, row in own.items():  # said again without the helper: every master value is where it was
        if json.loads(row["sources"])["identity"] == "nse_equity_master":
            assert {n: row[n] for n in enr.PROTECTED} == {n: new[key][n] for n in enr.PROTECTED}, key
    # the check reads the rows, so it sees a replacement however it came about
    forged = [dict(r) for r in new.values()]
    target = next(r for r in forged if r["symbol"] == "RELIANCE")
    target["name"], target["listing_date"] = "Reliance Industries Ltd (FMP spelling)", date(2024, 12, 30)
    assert enr.master_values_replaced(list(own.values()), forged) == [
        "NSE/EQ/RELIANCE: name 'Reliance Industries Limited' -> 'Reliance Industries Ltd (FMP spelling)'",
        "NSE/EQ/RELIANCE: listing_date datetime.date(1995, 11, 29) -> datetime.date(2024, 12, 30)"]

    real = enr._classify

    def overreach(row, profile):  # a matching rule that also takes FMP's name: exactly what must never ship
        if profile.company_name:
            row["name"] = profile.company_name
        return real(row, profile)

    monkeypatch.setattr(enr, "_classify", overreach)
    before = _tree(world)
    with pytest.raises(im.InstrumentMasterError, match=r"replaced 1 value\(s\) that came from the NSE equity master"):
        im.plan(world, enrichment=enr.PromotedProfiles())
    with pytest.raises(im.InstrumentMasterError, match="NSE/EQ/RELIANCE: name"):
        im.build(world, enrichment=enr.PromotedProfiles())
    assert _tree(world) == before


def test_enrich_does_not_modify_its_input_and_dates_the_classification_in_utc(world):
    rows = im.plan(world).rows
    untouched = [dict(r) for r in rows]
    ist = datetime(2026, 12, 22, 3, 0, tzinfo=datetime.strptime("+0530", "%z").tzinfo)  # 21:30 UTC the day before
    profile = enr.Profile("INFY.NS", "INE009A01021", None, "NSE", None, "Technology", None, None, None, ist, RAW_REF)
    out, section = enr.enrich(rows, [profile])
    assert rows == untouched
    infy = next(r for r in out if r["symbol"] == "INFY")
    assert (infy["sector"], infy["classification_asof"]) == ("Technology", date(2026, 12, 21))
    assert section["profiles"] == {"rows": 1, "with_valid_isin": 1, "nse_symbols": 1, "bse_symbols": 0}
    with pytest.raises(im.InstrumentMasterError, match=r"'INFY\.NS' appears twice"):
        enr.enrich(rows, [profile, profile])
    # an ISIN that fails its check digit is never matched on, whatever the profiles table says
    bad = enr._profile(_p("NEWETF.NS", "INF204KB14I3") | {"raw_ref": RAW_REF, "retrieved_at": RETRIEVED})
    assert bad.isin is None


# ── the two sources ──────────────────────────────────────────────────────────
def test_preview_of_unapproved_quarantine_data_can_be_planned_and_never_built(data, tmp_path, capsys):
    _grow(data)
    _quarantine_ingest(data, FMP_PROFILES)
    before = _tree(data)
    planned = im.plan(data, enrichment=enr.PreviewProfiles(date(2026, 12, 21)))
    assert planned.preview is True and planned.enrichment["kind"] == "preview_unapproved_ingest"
    assert (planned.enrichment["ingest"], planned.enrichment["approval"], planned.enrichment["gate_report_verdict"]) == \
        (INGEST_REF, None, None)
    section = planned.report["enrichment"]
    assert section["isin_coverage"]["NSE EQ"]["with_isin_after"] == 7 and section["master_values_replaced"] == 0
    assert section["conflicts"] and section["symbol_differs"] and len(section["isin_collisions"]) == 2
    markdown = im.render_markdown(planned.report, build_id=planned.build_id)
    assert "— PREVIEW" in markdown.splitlines()[0] and "**PREVIEW — nothing was built.**" in markdown
    assert "has NOT been approved" in markdown and "approval: none" in markdown

    with pytest.raises(im.InstrumentMasterError, match="unapproved quarantine data cannot be built"):
        im.build(data, enrichment=enr.PreviewProfiles(date(2026, 12, 21)))
    with pytest.raises(im.InstrumentMasterError, match="unknown enrichment source"):
        im.build(data, enrichment="quarantine/fmp")
    with pytest.raises(im.InstrumentMasterError, match="nothing to preview"):
        im.plan(data, enrichment=enr.PreviewProfiles(date(2026, 1, 1)))
    assert _tree(data) == before

    out = tmp_path / "evidence" / "preview.md"
    assert cli.main(["report", "--data-root", str(data), "--preview-fmp-ingest", "2026-12-21", "--out", str(out)]) == 0
    printed = capsys.readouterr().out
    assert printed.startswith("PREVIEW — the FMP profiles are read from UNAPPROVED quarantine data")
    assert printed.count("PREVIEW") >= 3 and "REPORT ONLY — nothing was written in the data folder." in printed
    assert "Values from the NSE master replaced by FMP: 0" in printed
    assert "**PREVIEW — nothing was built.**" in out.read_text() and _tree(data) == before
    for argv in (["build", "--preview-fmp-ingest", "2026-12-21"],
                 ["build", "--preview-fmp-ingest", "2026-12-21", "--enrich-with-fmp-profiles"],
                 ["report", "--preview-fmp-ingest", "2026-12-21", "--enrich-with-fmp-profiles"],
                 ["report", "--preview-fmp-ingest", "21-12-2026"],
                 ["report", "--preview-fmp-ingest", "2026-01-01"],
                 ["report", "--enrich-with-fmp-profiles"],  # nothing has been promoted here
                 ["build", "--enrich-with-fmp-profiles"]):
        assert cli.main([argv[0], "--data-root", str(data), *argv[1:]]) == 1, argv
        assert "REFUSED" in capsys.readouterr().out, argv
    assert _tree(data) == before and not (data / "lake" / "reference").exists()


def test_preview_and_promoted_build_of_the_same_profiles_enrich_alike(world):
    _quarantine_ingest(world, FMP_PROFILES)
    promoted = im.plan(world, enrichment=enr.PromotedProfiles())
    preview = im.plan(world, enrichment=enr.PreviewProfiles(date(2026, 12, 21)))
    assert preview.build_id != promoted.build_id  # a preview can never be mistaken for the build
    drop = ("source",)
    assert {k: v for k, v in preview.report["enrichment"].items() if k not in drop} == \
        {k: v for k, v in promoted.report["enrichment"].items() if k not in drop}
    for a, b in zip(promoted.rows, preview.rows, strict=True):  # only the citation differs
        assert {k: v for k, v in a.items() if k != "sources"} == {k: v for k, v in b.items() if k != "sources"}


def test_planning_a_preview_needs_only_the_standard_library(data):
    _grow(data)
    _quarantine_ingest(data, FMP_PROFILES)
    code = (
        f"import sys, datetime; sys.path.insert(0, r'{_REPO / 'services'}');"
        "from backtesting import instrument_master as im, instrument_enrichment as enr;"
        f"plan = im.plan(r'{data}', enrichment=enr.PreviewProfiles(datetime.date(2026, 12, 21)));"
        "assert plan.report['enrichment']['isin_coverage']['NSE EQ']['with_isin_after'] == 7;"
        "im.render_markdown(plan.report, build_id=plan.build_id);"
        "bad = sorted(m for m in ('pandas','numpy','pyarrow','qe') if m in sys.modules);"
        "print(bad); sys.exit(1 if bad else 0)"
    )
    out = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stdout + out.stderr


def test_enriched_build_records_its_source_and_its_id_follows_the_profiles_build(world):
    snapshot = pytest.importorskip("qe.data.snapshot")
    own_id = im.plan(world).build_id
    before = _tree(world)
    first = im.build(world, enrichment=enr.PromotedProfiles())
    build_dir = Path(first["build_dir"])
    assert first["already_existed"] is False and first["rows"] == 23 and first["build_id"] != own_id
    after = _tree(world)
    assert {k: v for k, v in after.items() if k in before} == before  # nothing that existed changed
    assert {k for k in set(after) - set(before) if not k.startswith("lake/reference/instruments")} == set()

    meta = json.loads((build_dir / BUILD_META).read_text())
    profiles_meta = json.loads(next(table_dir(world, PROFILES).glob("build=*/_build.json")).read_text())
    source = meta["source"]
    assert source["kind"] == "own_evidence_enriched_with_fmp_profiles" and source["lake_roots"] == [LEGACY, V2]
    assert (source["enrichment"]["table"], source["enrichment"]["build_id"]) == \
        ("lake/reference/fmp_profiles", profiles_meta["build_id"])
    assert source["enrichment"]["gate"] == profiles_meta["gate"] and source["enrichment"]["approval"] == profiles_meta["approval"]
    assert source["enrichment"]["approval"]["approved_by"] == "Test Operator" and source["enrichment"]["preview"] is False
    assert meta["coverage"]["enrichment"]["master_values_replaced"] == 0 and meta["schema_version"] == 1
    table = im.read_instruments(build_dir)  # same schema version, same columns: the loader reads it as before
    rows = {r["symbol"]: r for r in table.to_pylist()}
    assert tuple(table.column_names) == im.COLUMN_NAMES and table.num_rows == 23
    assert (rows["NEWETF"]["instrument_id"], rows["AAPL"]["venue"], rows["RELIANCE"]["sector"]) == \
        ("INF204KB14I2@NSE", "NASDAQ", "Energy")

    # the same inputs: the same build, nothing written. The un-enriched build is a different build beside it.
    again = im.build(world, enrichment=enr.PromotedProfiles())
    assert again["already_existed"] is True and again["build_id"] == first["build_id"] and _tree(world) == after
    plain = im.build(world)
    assert plain["build_id"] == own_id and json.loads((Path(plain["build_dir"]) / BUILD_META).read_text())["source"] == {
        "kind": "own_evidence", "lake_roots": [LEGACY, V2], "inputs": meta["source"]["inputs"]}

    # a second profiles build: it must be named, and it gives a different instrument build — even when,
    # as here, it differs only by a profile no row matches, so the rows come out the same
    other = _profiles_build(world, [*FMP_PROFILES, _p("UNRELATED.L", "GB0002374006", exchange="LSE")])
    with pytest.raises(im.InstrumentMasterError, match="2 builds of lake/reference/fmp_profiles exist"):
        im.plan(world, enrichment=enr.PromotedProfiles())
    with pytest.raises(im.InstrumentMasterError, match="no build 'nope'"):
        im.plan(world, enrichment=enr.PromotedProfiles("nope"))
    assert im.plan(world, enrichment=enr.PromotedProfiles(profiles_meta["build_id"])).build_id == first["build_id"]
    second = im.plan(world, enrichment=enr.PromotedProfiles(other))
    assert second.rows == im.plan(world, enrichment=enr.PromotedProfiles(profiles_meta["build_id"])).rows
    assert second.build_id not in (first["build_id"], own_id)
    newer = im.build(world, enrichment=enr.PromotedProfiles(other))
    assert newer["build_id"] == second.build_id and newer["already_existed"] is False

    pinned = im.snapshot(world, first["build_id"])  # the snapshot says what the build rests on
    assert pinned["scope"]["source"] == "own_evidence_enriched_with_fmp_profiles"
    assert pinned["scope"]["enrichment"] == {"table": "lake/reference/fmp_profiles", "build_id": profiles_meta["build_id"],
                                             "trust_state": "PROMOTED", "backtest_eligible": True}
    assert "enrichment" not in im.snapshot(world, own_id)["scope"]
    assert snapshot.verify_snapshot(world / LEGACY, snapshot.load_manifest(world / LEGACY, pinned["snapshot_id"])) == []


def test_profiles_build_must_be_intact_approved_and_the_declared_table(world):
    build_dir = next(table_dir(world, PROFILES).glob("build=*"))
    meta_path = build_dir / BUILD_META
    original = meta_path.read_text()
    meta = json.loads(original)
    for change, match in (
        ({"approval": meta["approval"] | {"approved_by": ""}}, "no passing gate report and human approval"),
        ({"approval": meta["approval"] | {"trust_state": "VALIDATED"}}, "no passing gate report and human approval"),
        ({"approval": None}, "no passing gate report and human approval"),
        ({"gate": meta["gate"] | {"verdict": "FAIL"}}, "no passing gate report and human approval"),
        ({"dataset": "profile"}, "is not a build of fmp profile_bulk"),
        ({"schema_version": 2}, "schema_version 2, this code reads 1"),
    ):
        meta_path.write_text(json.dumps(meta | change))
        with pytest.raises(im.InstrumentMasterError, match=match):
            im.plan(world, enrichment=enr.PromotedProfiles())
    meta_path.write_text(original)
    assert im.plan(world, enrichment=enr.PromotedProfiles()).preview is False
    (build_dir / PROFILES_FILE).write_bytes(b"tampered")
    with pytest.raises(im.InstrumentMasterError, match="does not match its own record"):
        im.plan(world, enrichment=enr.PromotedProfiles())
    with pytest.raises(im.InstrumentMasterError, match="does not match its own record"):
        im.build(world, enrichment=enr.PromotedProfiles())
    assert not (world / "lake" / "reference" / "instruments").exists()


def test_research_only_profiles_are_usable_and_the_build_says_so(world):
    research = _profiles_build(world, FMP_PROFILES[:8], approval={
        "trust_state": "RESEARCH_ONLY", "backtest_eligible": False, "eligibility_note": "research only",
        "approved_by": "Test Operator", "approved_on": "2026-12-22"})
    planned = im.plan(world, enrichment=enr.PromotedProfiles(research))
    assert planned.enrichment["approval"]["backtest_eligible"] is False
    assert "RESEARCH_ONLY" in im.render_markdown(planned.report, build_id=planned.build_id)
    assert "backtest-eligible: no" in im.render_markdown(planned.report, build_id=planned.build_id)


# ── the report and the operator command ──────────────────────────────────────
def test_enriched_report_gives_the_before_and_after_table_and_caps_long_lists(world):
    planned = im.plan(world, enrichment=enr.PromotedProfiles())
    markdown = im.render_markdown(planned.report, build_id=planned.build_id)
    assert markdown.startswith("# Instrument master — coverage report with FMP enrichment (stories E08-S1, E12-S1)\n")
    assert "PREVIEW" not in markdown and "## FMP enrichment (story E12-S1)" in markdown
    assert "PROMOTED, approved by Test Operator on 2026-12-22; backtest-eligible: yes" in markdown
    assert "| NSE EQ | 17 | 6 (35.3%) | 7 (41.2%) | 1 | 5 (29.4%) |" in markdown
    assert "| US | 5 | 0 (0.0%) | 2 (40.0%) | 2 | 1 (20.0%) |" in markdown
    assert "**Values from the NSE master replaced by FMP: 0**" in markdown
    assert "BSE cross-listings recorded (`provider_symbols.fmp_bse`): 3." in markdown
    assert "  - CONFL: ours INE467B01029, FMP CONFL.NS says INE090A01021; ours kept, nothing taken" in markdown
    assert "  - RENAMED: FMP lists INE062A01020 as OLDNAME.NS" in markdown
    assert "NSE equity rows without an ISIN that were NOT filled: 10 — ended: 1," in markdown
    assert "- US symbols with no usable FMP match: 3." in markdown and "  - OTCX: exchange_not_accepted (OTC)" in markdown
    assert "with a row: **25**; without: **0**" in markdown and "Built from our own evidence only" not in markdown
    assert "FMP's CURRENT classification" in markdown
    assert im.render_markdown(im.plan(world, enrichment=enr.PromotedProfiles()).report, build_id=planned.build_id) == markdown

    long = planned.report["enrichment"] | {"conflicts": [f"SYM{i:02d}: conflict" for i in range(30)]}
    lines = enr.render_section(long)
    assert "  - SYM24: conflict" in lines and "  - SYM25: conflict" not in lines
    assert "  - … 5 more not shown (30 in all)" in lines
    assert any(line.startswith("- Conflicts — our ISIN against FMP's for the same symbol: 30.") for line in lines)


def test_cli_enriches_from_a_promoted_build_for_report_and_build(world, tmp_path, capsys):
    before = _tree(world)
    out = tmp_path / "evidence" / "enriched.md"
    assert cli.main(["report", "--data-root", str(world), "--enrich-with-fmp-profiles", "--out", str(out)]) == 0
    printed = capsys.readouterr().out
    assert "PREVIEW" not in printed and "FMP profiles   promoted build" in printed
    assert "NSE EQ   rows with ISIN      6 before      7 after  of 17   (1 received one, 5 have a sector or industry)" in printed
    assert "US       rows with ISIN      0 before      2 after  of 5   (2 received one, 1 have a sector or industry)" in printed
    assert "BSE cross-listings 3   conflicts 1   symbol differs 1   ISIN collisions 2" in printed
    assert "Values from the NSE master replaced by FMP: 0" in printed and "REPORT ONLY" in printed
    assert _tree(world) == before and "## FMP enrichment (story E12-S1)" in out.read_text()

    profiles_id = json.loads(next(table_dir(world, PROFILES).glob("build=*/_build.json")).read_text())["build_id"]
    assert cli.main(["build", "--data-root", str(world), "--enrich-with-fmp-profiles", profiles_id]) == 0
    assert "(written)" in capsys.readouterr().out
    assert cli.main(["build", "--data-root", str(world), "--enrich-with-fmp-profiles"]) == 0
    assert "already existed" in capsys.readouterr().out
    assert cli.main(["build", "--data-root", str(world), "--enrich-with-fmp-profiles", "nope"]) == 1
    assert "REFUSED: no build 'nope'" in capsys.readouterr().out
    assert cli.main(["build", "--data-root", str(world)]) == 0  # the plain build is still there to be had
    assert len(list((world / "lake" / "reference" / "instruments").glob("build=*"))) == 2


# ══ US extension (story E12-S2) ══════════════════════════════════════════════
# Acceptance: a row for every US-universe symbol; each holder of a reused ticker gets its own
# row with dates; ambiguous cases are symbol-based and reported; NSE rows and existing builds
# unchanged (new build id only); the resolver uses the dates.
from backtesting import instrument_us as us  # noqa: E402
from backtesting.instrument_resolver import InstrumentResolver  # noqa: E402
from backtesting.providers.fmp import curators_reference as cr  # noqa: E402

US_RAW = "quarantine/fmp/dataset={}/ingest_date=2026-12-21#" + "cd" * 32


def _up(symbol: str, isin: str | None, *, ipo: date | None, active: bool | None = True, exchange: str = "NYSE",
        **fields) -> dict:
    """A profile row as the extension reads it (our column names plus provenance)."""
    return _p(symbol, isin, exchange=exchange, ipo_date=ipo, is_actively_trading=active, is_etf=False,
              is_fund=False, company_name=f"{symbol} Inc", **fields) | {
        "raw_ref": US_RAW.format("profile_bulk"), "retrieved_at": RETRIEVED}


def _dl(symbol: str, delisted: date, ipo: date | None, exchange: str = "NYSE") -> dict:
    return {"fmp_symbol": symbol, "company_name": f"{symbol} Old Co", "exchange": exchange, "ipo_date": ipo,
            "delisted_date": delisted, "raw_ref": US_RAW.format("delisted_companies"), "retrieved_at": RETRIEVED}


def _sc(day: date, old: str, new: str) -> dict:
    return {"change_date": day, "old_symbol": old, "new_symbol": new, "company_name": None,
            "raw_ref": US_RAW.format("symbol_changes"), "retrieved_at": RETRIEVED}


def _member(symbol: str, start: date = date(1990, 1, 2), end: date | None = None, reason: str = "added: x") -> dict:
    return {"index_id": "SP500", "instrument_id": None, "member_symbol_raw": symbol, "effective_from": start,
            "effective_to": end, "announced_date": None, "change_reason": reason,
            "raw_ref": US_RAW.format("sp500_constituent_history"), "retrieved_at": RETRIEVED}


def _current(symbol: str) -> dict:
    return {"fmp_symbol": symbol, "company_name": None, "date_first_added": None, "cik": None,
            "raw_ref": US_RAW.format("sp500_constituent"), "retrieved_at": RETRIEVED}


US_PROFILES = [
    _up("AAPL", "US0378331005", ipo=date(1980, 12, 12), exchange="NASDAQ"),
    _up("REUSE", "US5949181045", ipo=date(2015, 6, 1)),  # today's holder; an older company had REUSE until 2010
    _up("MERGE", "US4592001014", ipo=date(1995, 3, 1), active=False),  # its own delisted record, same IPO date
    _up("DOUBT", "US0640581007", ipo=date(2001, 1, 2), active=False),  # inactive; the delisted DOUBT has another IPO
    _up("RENAMED", "US1667641005", ipo=date(1980, 1, 2)),  # the ticker was renamed away from someone in 2019
    _up("ABC", "US03073E1055", ipo=date(1995, 4, 4), active=False),  # renamed to COR: one ISIN, two tickers
    _up("COR", "US03073E1055", ipo=date(1995, 4, 4)),
    _up("OTCCO", "US88579Y1010", ipo=date(1990, 1, 2), exchange="OTC"),
]
US_DELISTED = [
    _dl("REUSE", date(2010, 5, 3), date(1990, 1, 2)),
    _dl("MERGE", date(2021, 2, 1), date(1995, 3, 1)),
    _dl("DOUBT", date(2015, 1, 5), date(1990, 1, 2)),
    _dl("ABC", date(2023, 8, 30), date(1995, 4, 4)),
    _dl("AAPL", date(1999, 6, 30), date(1985, 1, 2)),  # an AAPL before ours: ended before our lake starts
    _dl("SPY", date(2010, 1, 4), date(2000, 1, 3)),  # inside our SPY lake years: reported, not added
    _dl("GONE", date(2021, 3, 1), None),  # no profile at all
]
US_CHANGES = [_sc(date(2019, 3, 19), "RENAMED", "RENAMEDOLD"), _sc(date(2023, 8, 30), "ABC", "COR")]
US_MEMBERS = ["REUSE", "MERGE", "DOUBT", "RENAMED", "ABC", "OTCCO", "GONE", "OLDTIMER", "AAPL"]


def _refs(profiles=US_PROFILES, delisted=US_DELISTED, changes=US_CHANGES, members=US_MEMBERS, current=("COR",)):
    return us.References(rows={"profiles": list(profiles), "delisted": list(delisted), "symbol_changes": list(changes),
                               "membership": [_member(s) for s in members], "current": [_current(s) for s in current]},
                         records={}, preview=False)


def _us_rows(rows: list[dict]) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    for row in rows:
        if row["market"] == "US":
            out.setdefault(row["symbol"], []).append(row)
    return out


def _resolver(rows: list[dict]) -> InstrumentResolver:
    return InstrumentResolver.from_rows(rows, build_id="ext")


def test_us_extension_gives_each_holder_of_a_reused_ticker_its_own_dated_row(data):
    rows, section = us.extend(im.plan(data).rows, _refs())
    reuse = _us_rows(rows)["REUSE"]
    assert [(r["instrument_id"], r["id_basis"], r["valid_from"], r["valid_to"], r["validity_precision"]) for r in reuse] == [
        ("US:REUSE@1990-01-02", "SYMBOL", date(1990, 1, 2), date(2010, 5, 3), "DAY"),
        ("US5949181045@NYSE", "ISIN", date(2015, 6, 1), None, "DAY")]
    assert reuse[0]["delisting_date"] == date(2010, 5, 3) and reuse[0]["name"] == "REUSE Old Co"
    assert json.loads(reuse[1]["sources"])["ticker_reuse"] == "clean"
    assert "REUSE: past 1990-01-02..2010-05-03, current 2015-06-01..open" in section["clean_reuse_tickers"]
    resolver = _resolver(rows)
    assert resolver.resolve("REUSE", date(2000, 1, 3)) == "US:REUSE@1990-01-02"
    assert resolver.resolve("REUSE", date(2020, 1, 2)) == "US5949181045@NYSE"
    assert resolver.resolve("REUSE", date(2012, 1, 2)) is None  # between holders: nobody we know of
    assert resolver.resolve("REUSE") is None  # two holders and no date: cannot say


def test_us_extension_merges_renames_and_doubts_by_dated_evidence_only(data):
    rows, section = us.extend(im.plan(data).rows, _refs())
    by = _us_rows(rows)
    (merge,) = by["MERGE"]  # inactive profile + its own delisted record (same IPO date): one row with the ISIN
    assert (merge["instrument_id"], merge["valid_from"], merge["valid_to"]) == (
        "US4592001014@NYSE", date(1995, 3, 1), date(2021, 2, 1))
    assert json.loads(merge["sources"])["identity"] == "fmp_profile+fmp_delisted"
    (renamed,) = by["RENAMED"]  # IPO 1980, but someone renamed RENAMED away in 2019: today's holder came after
    assert renamed["valid_from"] == date(2019, 3, 19)
    assert json.loads(renamed["sources"])["validity_from"] == "fmp_symbol_changes.old_symbol"
    doubt = by["DOUBT"]  # inactive profile matching no delisted record: identity in doubt, symbol-based
    assert all(r["id_basis"] == "SYMBOL" for r in doubt) and "DOUBT" in section["identity_in_doubt"]
    assert any("DOUBT: " in t and "inactive profile matches no delisted record" in t
               for t in section["ambiguous_tickers"])
    # one ISIN under the old and the new ticker of a rename: the current listing takes it
    assert by["COR"][0]["instrument_id"] == "US03073E1055@NYSE"
    assert by["ABC"][0]["id_basis"] == "SYMBOL"
    assert json.loads(by["ABC"][0]["sources"])["same_isin_as"] == "US03073E1055@NYSE"
    assert by["OTCCO"][0]["venue"] == "US" and by["OTCCO"][0]["id_basis"] == "SYMBOL"
    assert "OTCCO: OTC" in section["profile_exchange_not_accepted"]
    (oldtimer,) = by["OLDTIMER"]  # a member FMP knows nothing about: one undated symbol row, counted
    assert (oldtimer["instrument_id"], oldtimer["validity_precision"], oldtimer["valid_from"]) == (
        "US:OLDTIMER@undated", "NONE", None)
    assert section["universe"]["in_neither_profiles_nor_delisted"] == 1
    (gone,) = by["GONE"]
    assert (gone["instrument_id"], gone["valid_to"]) == ("US:GONE@to-2021-03-01", date(2021, 3, 1))


def test_us_extension_copies_base_rows_unchanged_and_respects_our_lake_rows(data):
    base = im.plan(data).rows
    rows, section = us.extend(base, _refs())
    assert len(rows) == len(base) + section["rows_added"]
    for old, new in zip(base, rows, strict=False):
        assert {k: v for k, v in new.items() if k != "schema_version"} == {
            k: v for k, v in old.items() if k != "schema_version"} and new["schema_version"] == 2
    by = _us_rows(rows)
    # AAPL is a lake row: no second current-holder row; the AAPL that ended in 1999 is added before it
    assert [(r["instrument_id"], r["valid_to"]) for r in by["AAPL"]] == [
        ("US:AAPL@2005", None), ("US:AAPL@1985-01-02", date(1999, 6, 30))]
    assert len(by["SPY"]) == 1 and section["delisted_inside_lake_years"] == [
        "SPY: delisted 2010-01-04 (FMP record) falls inside our lake years from 2005-01-01; not added, the lake "
        "row is kept"]
    assert us.base_values_changed(base, rows) == []
    tampered = [dict(r) for r in rows]
    tampered[0]["isin"] = "XX"
    assert us.base_values_changed(base, tampered) and section["universe"]["tickers"] == 11


def test_membership_spells_with_leave_and_return_and_unknown_start_resolve_through_the_extension(data):
    rows, _ = us.extend(im.plan(data).rows, _refs())
    changes = [
        {"date": "1995-01-03", "addedTicker": "REUSE", "removedTicker": ""},  # the old REUSE company
        {"date": "2009-06-01", "addedTicker": "", "removedTicker": "REUSE"},
        {"date": "2016-03-01", "addedTicker": "REUSE", "removedTicker": ""},  # the new one: leaves and returns
        {"date": "2018-03-01", "addedTicker": "", "removedTicker": "REUSE"},
        {"date": "2019-06-03", "addedTicker": "REUSE", "removedTicker": ""},
        {"date": "2001-01-02", "addedTicker": "", "removedTicker": "OLDTIMER"},  # start not in the source
        {"date": "2012-01-03", "addedTicker": "", "removedTicker": "MERGE"},  # start unknown, holder dated
    ]
    resp = cr.LandedResponse(request_hash="ab" * 32, params={}, retrieved_at=RETRIEVED, raw_ref=US_RAW.format("h"),
                             records=tuple(c | {"reason": "", "dateAdded": ""} for c in changes))
    events, count, _ = cr.history_events([resp])
    recon = cr.reconstruct(events, rows=count)
    got = {(r["member_symbol_raw"], r["effective_from"]): (r["effective_to"], r["instrument_id"])
           for r in cr.membership_rows(recon, _resolver(rows))}
    assert got == {
        ("REUSE", date(1995, 1, 3)): (date(2009, 5, 31), "US:REUSE@1990-01-02"),
        ("REUSE", date(2016, 3, 1)): (date(2018, 2, 28), "US5949181045@NYSE"),
        ("REUSE", date(2019, 6, 3)): (None, "US5949181045@NYSE"),
        ("OLDTIMER", date(1995, 1, 3)): (date(2001, 1, 1), "US:OLDTIMER@undated"),  # earliest possible start
        ("MERGE", date(1995, 1, 3)): (date(2012, 1, 2), "US4592001014@NYSE"),
    }


def test_resolver_enforces_day_dates_keeps_year_rows_lenient_and_strict_enforces_all():
    rows = [{"instrument_id": "LAKE", "provider_symbols": {"fmp": "L"}, "valid_from": date(2005, 1, 1),
             "valid_to": None, "validity_precision": "YEAR"},
            {"instrument_id": "DAYROW", "provider_symbols": {"fmp": "D"}, "valid_from": date(2015, 6, 1),
             "valid_to": None, "validity_precision": "DAY"},
            {"instrument_id": "UNDATED", "provider_symbols": {"fmp": "U"}, "valid_from": None, "valid_to": None,
             "validity_precision": "NONE"}]
    resolver = InstrumentResolver.from_rows(rows, build_id="t")
    assert resolver.resolve("L", date(1990, 1, 2)) == "LAKE"  # provider history may predate our first bar
    assert resolver.resolve("L", date(1990, 1, 2), strict=True) is None
    assert resolver.resolve("D", date(2010, 1, 4)) is None and resolver.resolve("D", date(2016, 1, 4)) == "DAYROW"
    assert resolver.resolve("D") == "DAYROW" and resolver.resolve("D", strict=True) is None
    assert resolver.resolve("U", date(1960, 1, 4), strict=True) == "UNDATED"


def test_resolver_reaches_back_to_listing_for_a_renamed_in_company_only(data):
    rows, _ = us.extend(im.plan(data).rows, _refs())
    resolver = _resolver(rows)
    by = _us_rows(rows)
    (cor,) = by["COR"]  # ABC -> COR on 2023-08-30, listed 1995: the same company, history served under COR
    assert json.loads(cor["sources"])["validity_from"] == "fmp_symbol_changes.new_symbol"
    assert cor["valid_from"] == date(2023, 8, 30) and cor["listing_date"] == date(1995, 4, 4)
    assert resolver.resolve("COR", date(2015, 6, 30)) == "US03073E1055@NYSE"
    assert resolver.resolve("COR", date(1990, 1, 2)) is None  # before the company listed
    assert resolver.resolve("COR", date(2015, 6, 30), strict=True) is None  # "who traded as COR then": nobody
    # RENAMED's holder came after a DIFFERENT company renamed away from the ticker: still dated by the ticker
    assert json.loads(by["RENAMED"][0]["sources"])["validity_from"] == "fmp_symbol_changes.old_symbol"
    assert resolver.resolve("RENAMED", date(2015, 6, 30)) is None
    assert resolver.resolve("RENAMED", date(2020, 1, 2)) == by["RENAMED"][0]["instrument_id"]
    # the same rule through the reduced rows callers hand the resolver
    assert InstrumentResolver.from_rows(us.resolver_rows(rows), build_id="x").resolve(
        "COR", date(2015, 6, 30)) == "US03073E1055@NYSE"


def test_a_renamed_in_row_never_takes_dates_another_holder_of_the_ticker_covers():
    renamed_in = {"validity_from": "fmp_symbol_changes.new_symbol"}
    resolver = InstrumentResolver.from_rows([
        # an older company held T until 2012 (delisted record) ...
        {"instrument_id": "US:T@2000-01-03", "provider_symbols": {"fmp": "T"}, "valid_from": date(2000, 1, 3),
         "valid_to": date(2012, 5, 1), "validity_precision": "DAY"},
        # ... and in 2018 another company, listed 1990, renamed INTO T
        {"instrument_id": "NEW@NYSE", "provider_symbols": {"fmp": "T"}, "valid_from": date(2018, 1, 2),
         "valid_to": None, "validity_precision": "DAY", "listing_date": date(1990, 1, 2),
         "sources": json.dumps(renamed_in)}], build_id="t")
    assert resolver.resolve("T", date(2005, 6, 30)) is None  # both could be meant: never the new holder alone
    assert resolver.resolve("T", date(2015, 6, 30)) == "NEW@NYSE"  # only the renamed-in company existed
    assert resolver.resolve("T", date(1995, 6, 30)) == "NEW@NYSE"
    assert resolver.resolve("T", date(1985, 6, 30)) is None  # before its listing
    assert resolver.resolve("T", date(2005, 6, 30), strict=True) == "US:T@2000-01-03"  # ticker dates unchanged
    assert resolver.resolve("T", date(2015, 6, 30), strict=True) is None
    # without a listing date the rename date stays the start
    bare = InstrumentResolver.from_rows([{"instrument_id": "X", "provider_symbols": {"fmp": "X"},
                                          "valid_from": date(2018, 1, 2), "validity_precision": "DAY",
                                          "sources": renamed_in}], build_id="t")
    assert bare.resolve("X", date(2015, 6, 30)) is None and bare.resolve("X", date(2019, 1, 2)) == "X"


# ── the US extension build ───────────────────────────────────────────────────
APPROVED = {"trust_state": "PROMOTED", "backtest_eligible": True, "eligibility_note": "", "approved_by": "Test Operator",
            "approved_on": "2026-12-22"}


def _evidence_build(data: Path, *, table: str, dataset: str, columns, rows: list[dict], version: str = "1",
                    approved: bool = True, preview: bool = False, second: int = 0) -> str:
    stamped = [r | {"provider": "fmp", "provider_dataset": dataset, "schema_version": 1} for r in rows]
    build_id = hashlib.sha256(json.dumps([table, version, stamped], sort_keys=True, default=str).encode()).hexdigest()[:16]
    meta = {"build_id": build_id, "provider": "fmp", "dataset": dataset, "lake": "lake", "table": table,
            "schema_version": 1, "curator_version": version, "source": {"ingest": "quarantine/x"},
            "gate": {"verdict": "PASS"} if approved else {"report_verdict_on_disk": "PASS"},
            "approval": APPROVED if approved else None, "created_utc": f"2026-12-22T00:00:{second:02d}+00:00"}
    if preview:
        meta["preview"] = True
    commit_build(data / "lake" / table, build_id,
                 lambda tmp: write_parquet_files(columns, {"part-0.parquet": stamped}, tmp,
                                                 metadata={"schema_version": "1"}),
                 lambda files: meta | {"rows": len(stamped), "files": files})
    return build_id


def _us_world(data: Path, *, approved: bool = True, preview: bool = False) -> tuple[str, us.ReferenceSources]:
    pytest.importorskip("pyarrow")
    base = im.build(data)["build_id"]
    refs = _refs()
    resolver = InstrumentResolver.from_lake(data, base)
    ids = {
        "profiles": _evidence_build(data, table=PROFILES.table, dataset="profile_bulk", columns=PROFILES.all_columns(),
                                    rows=[{k: v for k, v in r.items() if k in {c.name for c in PROFILES.all_columns()}}
                                          for r in refs.rows["profiles"]], approved=True),
        "delisted": _evidence_build(data, table=cr.DELISTED_TABLE, dataset=cr.DELISTED,
                                    columns=cr.DELISTED_CURATOR.all_columns(), rows=refs.rows["delisted"],
                                    approved=approved, preview=preview),
        "symbol_changes": _evidence_build(data, table=cr.SYMBOL_CHANGES_TABLE, dataset=cr.SYMBOL_CHANGES,
                                          columns=cr.SYMBOL_CHANGES_CURATOR.all_columns(),
                                          rows=refs.rows["symbol_changes"], approved=approved, preview=preview),
        "membership": _evidence_build(data, table=cr.MEMBERSHIP_TABLE, dataset=cr.SP500_HISTORY,
                                      columns=cr.INDEX_MEMBERSHIP.all_columns(),
                                      rows=[r | {"effective_from": date(1990, 1, 2) + (date(1990, 1, 3) - date(1990, 1, 2)) * n}
                                            for n, r in enumerate(refs.rows["membership"])],
                                      version=f"1+instruments={resolver.build_id}", approved=approved, preview=preview),
        "current": _evidence_build(data, table=cr.SP500_CURRENT_TABLE, dataset=cr.SP500_CURRENT,
                                   columns=cr.SP500_CURRENT_CURATOR.all_columns(), rows=refs.rows["current"],
                                   approved=approved, preview=preview),
    }
    return base, us.ReferenceSources(**ids, allow_unapproved=preview)


def test_us_extension_build_is_new_schema_2_leaves_the_base_untouched_and_the_resolver_reads_it(data, monkeypatch):
    base, sources = _us_world(data)
    base_dir = data / "lake" / "reference" / "instruments" / f"build={base}"
    before = _tree(base_dir)
    monkeypatch.setattr(us, "_real_data_root", lambda: data.parent / "elsewhere")
    result = us.build(data, base, sources)
    assert result["already_existed"] is False and result["build_id"] != base and result["schema_version"] == 2
    assert _tree(base_dir) == before
    assert result["source"]["kind"] == "us_extension" and result["source"]["base_build"] == base
    assert result["preview"] is False and result["source"]["lake_roots"] == list(im.DEFAULT_ROOTS)
    table = im.read_instruments(Path(result["build_dir"]))
    assert tuple(table.column_names) == im.COLUMN_NAMES and table.schema.metadata[b"schema_version"] == b"2"
    assert im.read_instruments(base_dir).schema.metadata[b"schema_version"] == b"1"  # both versions are readable
    resolver = InstrumentResolver.from_lake(data, result["build_id"])
    assert resolver.resolve("REUSE", date(2000, 1, 3)) == "US:REUSE@1990-01-02"
    assert resolver.resolve("RELIANCE") is None and resolver.resolve("RELIANCE", key="nse") == "INE002A01018@NSE"
    again = us.build(data, base, sources)
    assert again["already_existed"] is True and again["build_id"] == result["build_id"]
    with pytest.raises(im.InstrumentMasterError, match="schema 2"):
        us.plan(data, result["build_id"], sources)  # an extension is not a base


def test_us_extension_refuses_unapproved_evidence_and_previews_only_outside_the_data_folder(data, monkeypatch):
    base, sources = _us_world(data, approved=False, preview=True)
    strict = us.ReferenceSources(**{k: getattr(sources, k) for k in us.REF_TABLES})
    with pytest.raises(im.InstrumentMasterError, match="no passing gate report and human approval"):
        us.plan(data, base, strict)
    monkeypatch.setattr(us, "_real_data_root", lambda: data)  # pretend this IS the repository's data folder
    with pytest.raises(im.InstrumentMasterError, match="refused for the repository's data folder"):
        us.build(data, base, sources)
    monkeypatch.setattr(us, "_real_data_root", lambda: data.parent / "elsewhere")
    planned = us.plan(data, base, sources)
    assert planned.preview is True and "PREVIEW" in us.render_markdown(planned.report, build_id=planned.build_id)
    built = us.build(data, base, sources)
    assert built["preview"] is True and built["source"]["preview"] is True


def test_cli_extend_us_reports_then_writes_only_when_asked(data, tmp_path, capsys, monkeypatch):
    base, sources = _us_world(data)
    args = ["extend-us", "--data-root", str(data), "--base", base]
    for key in us.REF_TABLES:
        args += [f"--{key.replace('_', '-')}-build", getattr(sources, key)]
    before = _tree(data)
    out = tmp_path / "us.md"
    assert cli.main([*args, "--out", str(out)]) == 0
    printed = capsys.readouterr().out
    assert "REPORT ONLY" in printed and "Universe       11 tickers" in printed and _tree(data) == before
    assert "# Instrument master — US extension (story E12-S2)" in out.read_text()
    assert cli.main([*args, "--write"]) == 0 and "(written)" in capsys.readouterr().out
    assert cli.main(["stage-preview", "--ingest-date", "2026-12-21", "--instruments-build", base]) == 1
    assert "needs --data-root" in capsys.readouterr().out
    monkeypatch.setattr(us, "_real_data_root", lambda: data)
    assert cli.main(["stage-preview", "--data-root", str(data), "--ingest-date", "2026-12-21",
                     "--instruments-build", base]) == 1
    assert "refused for the repository's data folder" in capsys.readouterr().out
