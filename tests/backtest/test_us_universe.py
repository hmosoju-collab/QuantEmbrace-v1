"""Tests for the survivorship-free US universe loader (story E15-S3), and for the
preview path it is tried on: quarantine ingests staged into PREVIEW builds under a
scratch data root, the US extension of the instrument master, membership re-mapped
with that extension, and the loader on pinned builds.

Offline: a synthetic data root in a temp directory; nothing is fetched.

Run:  python -m pytest tests/backtest/test_us_universe.py -q
"""

from __future__ import annotations

from datetime import UTC, date, datetime
import gzip
import hashlib
import json
from pathlib import Path
import sys

import pytest

_REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_REPO / "services"))

from backtesting import instrument_master as im  # noqa: E402
from backtesting import instrument_us as us  # noqa: E402
from backtesting.instrument_resolver import InstrumentResolver  # noqa: E402
from backtesting.providers import fmp  # noqa: E402
from backtesting.providers.base import FetchRequest  # noqa: E402
from backtesting.providers.fmp import curators_reference as cr  # noqa: E402
from backtesting.providers.fmp.curators import PROFILES  # noqa: E402
from backtesting.providers.promote import commit_build, write_parquet_files  # noqa: E402
from backtesting.us_universe import Member, UniverseError, USUniverse, render_coverage  # noqa: E402

RETRIEVED = datetime(2026, 12, 21, 12, 0, tzinfo=UTC)
DAY = "2026-12-21"


# ── the loader on rows ───────────────────────────────────────────────────────
def _m(symbol: str, start: date, end: date | None, instrument: str | None, *, known: bool = True) -> dict:
    reason = "added: x" if known else f"{cr.START_UNKNOWN_PREFIX} (start unknown) | removed: y"
    return {"index_id": "SP500", "instrument_id": instrument, "member_symbol_raw": symbol, "effective_from": start,
            "effective_to": end, "announced_date": None, "change_reason": reason, "retrieved_at": RETRIEVED}


def _i(instrument: str, symbol: str, basis: str = "ISIN", precision: str = "DAY") -> dict:
    return {"instrument_id": instrument, "provider_symbols": json.dumps({"fmp": symbol}), "valid_from": None,
            "valid_to": None, "validity_precision": precision, "id_basis": basis}


MEMBERS = [
    _m("AAPL", date(1982, 11, 18), None, "US0378331005@NASDAQ"),
    _m("GONE", date(1957, 3, 4), date(2004, 6, 30), "US:GONE@undated", known=False),  # delisted, start unknown
    _m("RET", date(1990, 1, 2), date(1995, 2, 28), "RET_ID"),  # leaves and returns
    _m("RET", date(2001, 7, 1), None, "RET_ID"),
    _m("BK", date(1995, 3, 30), None, None),  # renamed BNY later; the log still says BK
    _m("OLD", date(1960, 1, 4), date(1999, 12, 31), None),
]
INSTRUMENTS = [_i("US0378331005@NASDAQ", "AAPL"), _i("US:GONE@undated", "GONE", "SYMBOL", "NONE"),
               _i("RET_ID", "RET"), _i("US0640581007@NYSE", "BNY")]
CHANGES = [{"change_date": date(2026, 5, 21), "old_symbol": "BK", "new_symbol": "BNY"},
           {"change_date": date(1990, 1, 1), "old_symbol": "BK", "new_symbol": "EARLIER"}]


def _universe(**kwargs) -> USUniverse:
    return USUniverse(MEMBERS, INSTRUMENTS, membership_build="m", instruments_build="i", **kwargs)


def test_members_on_a_date_include_delisted_names_and_the_raw_symbol_always():
    universe = _universe()
    assert universe.as_of == date(2026, 12, 21)
    on = universe.members(date(1999, 6, 30), include_unknown_start=True)
    assert [(m.symbol_raw, m.instrument_id, m.start_known) for m in on] == [
        ("AAPL", "US0378331005@NASDAQ", True), ("BK", None, True), ("GONE", "US:GONE@undated", False),
        ("OLD", None, True)]

    def symbols(day, unknown=True):
        return [m.symbol_raw for m in universe.members(day, include_unknown_start=unknown)]

    assert symbols(date(1993, 6, 30)) == ["AAPL", "GONE", "OLD", "RET"]
    assert symbols(date(1998, 1, 2)) == ["AAPL", "BK", "GONE", "OLD"]  # RET away
    assert symbols(date(1999, 6, 30), unknown=False) == ["AAPL", "BK", "OLD"]


def test_the_unknown_start_choice_is_required_and_recorded():
    # counting a spell from the start of the source history before it is proven is a lookahead /
    # survivorship bias, leaving it out undercounts: neither is a silent default
    universe = _universe()
    for call in (lambda: universe.members(date(1999, 6, 30)), lambda: universe.coverage_on(date(1999, 6, 30)),
                 lambda: universe.coverage_by_year([1999])):
        with pytest.raises(TypeError, match="include_unknown_start"):
            call()
    with pytest.raises(UniverseError, match="True or False"):
        universe.members(date(1999, 6, 30), include_unknown_start=None)
    assert universe.coverage_on(date(1999, 6, 30), include_unknown_start=False)["include_unknown_start"] is False
    table = universe.coverage_by_year([1999], include_unknown_start=True)
    assert table[1999]["include_unknown_start"] is True and render_coverage(table)[2].endswith("| yes |")


def test_renames_are_followed_only_for_open_spells_and_say_so():
    with pytest.raises(UniverseError, match="needs a symbol-changes build"):
        _universe().members(date(2026, 6, 1), include_unknown_start=True, follow_renames=True)
    universe = _universe(symbol_changes=CHANGES)

    def member(day, symbol):
        return next(m for m in universe.members(day, include_unknown_start=True, follow_renames=True)
                    if m.symbol_raw == symbol)

    bk = member(date(2026, 6, 1), "BK")
    assert bk == Member("BK", "US0640581007@NYSE", date(1995, 3, 30), None, True, via_rename="BNY")
    # a rename made BEFORE the spell began is another holder's and is not followed; closed spells are never retried
    old = member(date(1990, 6, 1), "OLD")
    assert old.instrument_id is None and old.via_rename is None


def test_coverage_by_year_counts_resolvable_members_and_their_kind_of_id():
    universe = _universe(symbol_changes=CHANGES)
    table = universe.coverage_by_year([1999, 2026], include_unknown_start=True, follow_renames=True)
    assert table[1999] == {"date": "1999-12-31", "members": 4, "with_instrument_id": 3, "share_with_instrument_id": 0.75,
                           "isin_basis": 2, "symbol_basis": 1, "id_row_without_dates": 1, "without_instrument_id": 1,
                           "start_unknown": 1, "via_rename": 1, "id_withheld_outside_validity": 0,
                           "include_unknown_start": True}
    assert table[2026]["date"] == "2026-12-21" and table[2026]["members"] == 3 and table[2026]["via_rename"] == 1
    assert render_coverage(table)[2].startswith("| 1999 (1999-12-31) | 4 | 3 | 75.0% |")
    without_renames = universe.coverage_on(date(1999, 12, 31), include_unknown_start=True)
    assert without_renames["with_instrument_id"] == 2


# ── staged preview, extension, loader on pinned builds ───────────────────────
def _ingest(root: Path, dataset: str, records: list[dict], params: dict | None = None) -> Path:
    spec = fmp.load_fmp_catalog()[dataset]
    params = params or {}
    body = json.dumps(records).encode()
    request_hash = FetchRequest(dataset, spec.path, params).request_hash()
    ingest = root / "quarantine" / "fmp" / f"dataset={dataset}" / f"ingest_date={DAY}"
    (ingest / "responses").mkdir(parents=True)
    (ingest / "responses" / f"{request_hash}.json.gz").write_bytes(gzip.compress(body))
    (ingest / "_manifest.jsonl").write_text(json.dumps({
        "dataset": dataset, "path": spec.path, "params": params, "request_hash": request_hash,
        "body_file": f"responses/{request_hash}.json.gz", "sha256": hashlib.sha256(body).hexdigest(), "status": 200,
        "ts_utc": RETRIEVED.isoformat()}) + "\n")
    return ingest


def _chg(day: str, added: str = "", removed: str = "") -> dict:
    return {"date": day, "addedTicker": added, "removedTicker": removed, "reason": "", "symbol": added or removed}


PROFILE_ROWS = [  # (symbol, isin, exchange, ipo, active)
    ("AAPL", "US0378331005", "NASDAQ", date(1980, 12, 12), True),
    ("NEWCO", "US5949181045", "NYSE", date(2015, 6, 1), True),
    ("BNY", "US0640581007", "NYSE", date(2007, 7, 1), True),
    ("BK", "US0640581007", "NYSE", date(1973, 5, 3), False),
]


def _profiles_build(root: Path) -> str:
    names = [c.name for c in PROFILES.all_columns()]
    rows = [dict.fromkeys(names) | {"fmp_symbol": s, "isin": i, "isin_as_given": i, "exchange": e, "ipo_date": ipo,
                                    "is_actively_trading": a, "company_name": f"{s} Inc", "provider": "fmp",
                                    "provider_dataset": "profile_bulk", "raw_ref": "quarantine/x#" + "ab" * 32,
                                    "retrieved_at": RETRIEVED, "schema_version": 1}
            for s, i, e, ipo, a in PROFILE_ROWS]
    meta = {"build_id": "profiles0000001", "provider": "fmp", "dataset": "profile_bulk", "lake": "lake",
            "table": PROFILES.table, "schema_version": 1, "curator_version": "1", "gate": {"verdict": "PASS"},
            "approval": {"trust_state": "PROMOTED", "approved_by": "Test Operator", "backtest_eligible": True},
            "created_utc": "2026-12-22T00:00:00+00:00"}
    commit_build(root / "lake" / PROFILES.table, meta["build_id"],
                 lambda tmp: write_parquet_files(PROFILES.all_columns(), {"part-0.parquet": rows}, tmp,
                                                 metadata={"schema_version": "1"}),
                 lambda files: meta | {"rows": len(rows), "files": files})
    return meta["build_id"]


@pytest.fixture
def scratch(tmp_path, monkeypatch) -> Path:
    pytest.importorskip("pyarrow")
    root = tmp_path / "scratch"
    monkeypatch.setattr(us, "_real_data_root", lambda: tmp_path / "the-real-data-folder")
    (root / im.NSE_MASTER_REL).parent.mkdir(parents=True)
    (root / im.NSE_MASTER_REL).write_text("SYMBOL,NAME OF COMPANY, SERIES, DATE OF LISTING, ISIN NUMBER\n")
    for year in range(2005, 2027):
        folder = root / "lake" / "ohlcv" / "market=US" / "segment=EQ" / "symbol=AAPL" / "interval=1d" / f"year={year}"
        folder.mkdir(parents=True)
        (folder / "part-0.parquet").write_bytes(b"")
    _ingest(root, cr.SP500_HISTORY, [
        _chg("1957-03-04", added="OLDCO"), _chg("1982-11-18", added="AAPL"), _chg("1995-03-30", added="BK"),
        _chg("2003-01-02", removed="OLDCO", added="NEWCO"), _chg("2005-06-01", removed="NEWCO"),  # NEWCO: another co.
        _chg("2016-01-04", added="NEWCO"), _chg("2010-02-01", removed="GHOST")])
    _ingest(root, cr.SP500_CURRENT, [{"symbol": s, "name": s} for s in ("AAPL", "BNY", "NEWCO")])
    _ingest(root, cr.DELISTED, [{"symbol": "NEWCO", "companyName": "Old Newco", "exchange": "NYSE",
                                 "ipoDate": "1999-01-04", "delistedDate": "2005-06-03"}], {"page": 0})
    _ingest(root, cr.SYMBOL_CHANGES, [{"date": "2026-05-21", "oldSymbol": "BK", "newSymbol": "BNY"}],
            {"limit": 20000})
    return root


def _stage(root: Path, instruments: str, datasets=(cr.DELISTED, cr.SYMBOL_CHANGES, cr.SP500_CURRENT,
                                                  cr.SP500_HISTORY)) -> dict[str, str]:
    curators = cr.curators(InstrumentResolver.from_lake(root, instruments))
    ids = {}
    for dataset in datasets:
        ref = f"quarantine/fmp/dataset={dataset}/ingest_date={DAY}"
        ids[dataset] = us.stage_preview_build(root, curators[dataset], root / ref, ingest_ref=ref)["build_id"]
    return ids


def test_preview_pipeline_on_pinned_builds_gives_a_survivorship_free_universe(scratch, tmp_path, monkeypatch):
    base = im.build(scratch, roots=("lake",))["build_id"]
    ids = _stage(scratch, base)
    meta = json.loads(next((scratch / "lake" / cr.MEMBERSHIP_TABLE).glob("build=*/_build.json")).read_text())
    assert meta["preview"] is True and meta["approval"] is None and meta["curator_version"].endswith(f"+instruments={base}")
    sources = us.ReferenceSources(profiles=_profiles_build(scratch), delisted=ids[cr.DELISTED],
                                  symbol_changes=ids[cr.SYMBOL_CHANGES], membership=ids[cr.SP500_HISTORY],
                                  current=ids[cr.SP500_CURRENT], allow_unapproved=True)
    built = us.build(scratch, base, sources)
    ext = built["build_id"]
    assert built["coverage"]["us_extension"]["base_us_rows_without_fmp_symbol"] == ["AAPL"]
    remapped = _stage(scratch, ext, (cr.SP500_HISTORY,))[cr.SP500_HISTORY]

    with pytest.raises(UniverseError, match="pin both builds"):
        USUniverse.from_lake(scratch, membership_build=remapped, instruments_build="")
    with pytest.raises(UniverseError, match="no passing gate report"):
        USUniverse.from_lake(scratch, membership_build=remapped, instruments_build=ext)
    with pytest.raises(UniverseError, match=f"was mapped with instruments build {base}"):
        USUniverse.from_lake(scratch, membership_build=ids[cr.SP500_HISTORY], instruments_build=ext,
                             allow_unapproved=True)
    universe = USUniverse.from_lake(scratch, membership_build=remapped, instruments_build=ext,
                                    symbol_changes_build=ids[cr.SYMBOL_CHANGES], current_build=ids[cr.SP500_CURRENT],
                                    allow_unapproved=True)
    got = {m.symbol_raw: m for m in universe.members(date(2004, 6, 30), include_unknown_start=True)}
    assert set(got) == {"AAPL", "BK", "GHOST", "NEWCO"}  # NEWCO here is the company delisted in 2005
    assert got["NEWCO"].instrument_id == "US:NEWCO@1999-01-04" and got["GHOST"].start_known is False
    # the base build here is NOT enriched, so its AAPL lake row has no FMP symbol to resolve through; the
    # extension keeps base rows as they are and lists such rows in its report
    assert got["AAPL"].instrument_id is None
    later = {m.symbol_raw: m for m in universe.members(date(2026, 6, 30), include_unknown_start=True,
                                                        follow_renames=True)}
    assert later["NEWCO"].instrument_id == "US5949181045@NYSE"  # today's NEWCO, a different company
    # the open NEWCO spell began 2016-01-04; today's NEWCO listed 2015-06-01: valid on both dates checked
    withheld = USUniverse(
        [_m("FOXA", date(2004, 12, 17), None, "FOX_CORP")],
        [{"instrument_id": "FOX_CORP", "provider_symbols": {"fmp": "FOXA"}, "valid_from": date(2019, 3, 19),
          "valid_to": None, "validity_precision": "DAY", "id_basis": "ISIN"}],
        membership_build="m", instruments_build="i").members(date(2010, 6, 30), include_unknown_start=True)
    assert withheld == [Member("FOXA", None, date(2004, 12, 17), None, True, None, withheld_id="FOX_CORP")]
    renamed = USUniverse(  # Ball: the ticker is BALL only since its own rename in 2022; the company is older
        [_m("BALL", date(1984, 10, 4), None, "BALL_CORP")],
        [{"instrument_id": "BALL_CORP", "provider_symbols": {"fmp": "BALL"}, "valid_from": date(2022, 5, 10),
          "valid_to": None, "validity_precision": "DAY", "listing_date": date(1990, 1, 2), "id_basis": "ISIN",
          "sources": json.dumps({"validity_from": "fmp_symbol_changes.new_symbol"})}],
        membership_build="m", instruments_build="i")
    assert renamed.members(date(2005, 6, 30), include_unknown_start=True)[0].instrument_id == "BALL_CORP"
    # before it was listed at all
    assert renamed.members(date(1985, 6, 28), include_unknown_start=True)[0].withheld_id == "BALL_CORP"
    merged_open = USUniverse(  # an open merged spell (duplicate addition) mapped to a row dated from 1980
        [_m("WFC", date(1976, 7, 1), None, "WELLS") | {"change_reason": "DUPLICATE_ADD: added again on 1987-04-23"}],
        [{"instrument_id": "WELLS", "provider_symbols": {"fmp": "WFC"}, "valid_from": date(1980, 3, 17),
          "valid_to": None, "validity_precision": "DAY", "id_basis": "ISIN",
          "sources": json.dumps({"validity_from": "fmp_profile.ipo_date"})}],
        membership_build="m", instruments_build="i")
    # before the row's evidence
    assert merged_open.members(date(1978, 6, 30), include_unknown_start=True)[0].withheld_id == "WELLS"
    assert merged_open.members(date(1990, 6, 29), include_unknown_start=True)[0].instrument_id == "WELLS"
    stale = USUniverse([_m("PARA", date(1994, 9, 29), None, "PARABOLIC"), _m("BK", date(1995, 3, 30), None, None)],
                       [_i("PARABOLIC", "PARA"), _i("BNY_ID", "BNY")], membership_build="m", instruments_build="i",
                       symbol_changes=[{"change_date": date(2026, 5, 21), "old_symbol": "BK", "new_symbol": "BNY"}],
                       current=["BNY"])  # PARA's removal is missing from the log; BK was renamed BNY
    got = {m.symbol_raw: m for m in stale.members(date(2026, 6, 30), include_unknown_start=True, follow_renames=True)}
    assert got["PARA"].instrument_id is None and got["PARA"].withheld_id == "PARABOLIC"
    assert got["BK"].instrument_id == "BNY_ID"
    assert later["BK"].instrument_id == "US0640581007@NYSE" and later["BK"].via_rename == "BNY"
    old = {m.symbol_raw: m for m in universe.members(date(1990, 1, 2), include_unknown_start=True)}
    assert old["OLDCO"].instrument_id == "US:OLDCO@undated"  # FMP knows nothing about it: an undated symbol row
    coverage = universe.coverage_by_year([1990, 2004, 2026], include_unknown_start=True, follow_renames=True)
    assert coverage[2026]["members"] == 3 and coverage[2026]["with_instrument_id"] == 2  # AAPL: see above


def test_staging_a_preview_is_refused_for_the_repository_data_folder(scratch, monkeypatch):
    base = im.build(scratch, roots=("lake",))["build_id"]
    monkeypatch.setattr(us, "_real_data_root", lambda: scratch)
    with pytest.raises(im.InstrumentMasterError, match="refused for the repository's data folder"):
        _stage(scratch, base, (cr.DELISTED,))
    assert not (scratch / "lake" / cr.DELISTED_TABLE).exists()
