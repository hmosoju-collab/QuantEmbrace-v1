"""Tests for ``qe.data.fundamentals``: pinned, point-in-time fundamentals for qe (story E16-S1).

Fixture builds are written with the promote writers (``commit_build`` + the curator's own Parquet
writer, rows mapped by the real FMP statement curator) and pinned with the real
``promote.snapshot_build`` -> ``qe.data.snapshot.create_snapshot``. Everything lives under tmp_path.

What is proven:
    * a row whose stored available_at is one second after the cutoff is invisible; at the cutoff it is served
    * ESTIMATED is refused without an opt-in, served with one, and the opt-in and its reason are recorded
    * a RESEARCH_ONLY build is refused without an opt-in; so is a build "approved" in a dress rehearsal
    * a consistently edited snapshot (file + its size/hash in the manifest + scope) is refused: the
      id is recomputed from the manifest's entries
    * a tampered file fails (at open, and on a read after open); a partial or foreign snapshot fails
    * revisions across two pinned builds: repeat dropped, restatement usable from the session after first seen
    * parity with services/backtesting/fundamentals_loader.py on the same builds (this test imports both;
      qe modules import neither backtesting nor services)
    * the panel helper gives the latest period's value as of each date
"""

from __future__ import annotations

import ast
from datetime import UTC, date, datetime, timedelta
import hashlib
import json
from pathlib import Path
import subprocess
import sys

import pytest

pytest.importorskip("pyarrow")

from backtesting import fundamentals_loader as fl
from backtesting import pit
from backtesting.instrument_resolver import InstrumentResolver
from backtesting.providers import promote
from backtesting.providers.fmp import curators_fundamentals as cf
from backtesting.providers.registry import REHEARSAL_APPROVER
from backtesting.providers.validate import LandedResponse
from backtesting.reference_tables import CORE_LINE_ITEMS, FUNDAMENTALS

from qe.data import fundamentals as qf
from qe.data.pinned_build import PinnedBuildError, snapshot_id_for
from qe.data.snapshot import create_snapshot, verify_snapshot

REPO = Path(__file__).resolve().parents[2]
AAPL, RELIANCE = "US0378331005@NASDAQ", "INE002A01018@NSE"
RESOLVER = InstrumentResolver.from_rows([
    {"instrument_id": AAPL, "provider_symbols": {"fmp": "AAPL"}},
    {"instrument_id": RELIANCE, "provider_symbols": {"fmp": "RELIANCE.NS"}},
], build_id="inst-test")
WD = pit.WeekdaySessions()
CURATORS = cf.curators(RESOLVER, sessions={pit.US: WD, pit.NSE: WD})
APPROVED = {"trust_state": "PROMOTED", "backtest_eligible": True, "approved_by": "Test Operator"}
RESEARCH = {"trust_state": "RESEARCH_ONLY", "backtest_eligible": False, "approved_by": "Test Operator"}
FIRST_PULL = datetime(2026, 12, 22, 16, 5, tzinfo=UTC)
REPULL = datetime(2027, 1, 20, 16, 5, tzinfo=UTC)  # a Wednesday


def stmt(symbol: str, period_end: str, filing: str, period: str, fy: str, *, net=100, revenue=1000,
         currency="USD") -> dict:
    return {"date": period_end, "symbol": symbol, "reportedCurrency": currency, "cik": "1", "filingDate": filing,
            "acceptedDate": f"{filing} 16:05:00", "fiscalYear": fy, "period": period, "revenue": revenue,
            "netIncome": net, "epsDiluted": 1.0}


def promote_build(data_root: Path, dataset: str, records_by_symbol: dict[str, list[dict]], *,
                  retrieved: datetime, approval: dict, period: str = "quarter") -> tuple[Path, str]:
    """Write one fundamentals build the way ``promote`` does and pin it with ``snapshot_build``.
    Returns (build directory, snapshot id)."""
    ingest = f"quarantine/fmp/dataset={dataset}/ingest_date={retrieved.date()}"
    responses = []
    for symbol, records in records_by_symbol.items():
        h = hashlib.sha256(f"{dataset}:{retrieved}:{symbol}".encode()).hexdigest()
        responses.append(LandedResponse(h, {"symbol": symbol, "period": period}, retrieved, f"{ingest}#{h}",
                                        tuple(records)))
    rows, _ = cf.map_dataset(dataset, responses, RESOLVER, sessions=WD)
    stamped = {rel: [{"provider": "fmp", "provider_dataset": dataset, "schema_version": 1, **r} for r in rs]
               for rel, rs in rows.items()}
    curator = CURATORS[dataset]
    fingerprint = hashlib.sha256(f"{dataset}:{retrieved}".encode()).hexdigest()
    build_id = promote.build_id_for(curator, provider="fmp", content_fingerprint=fingerprint)

    def meta_for(files: list[dict]) -> dict:
        return {"build_id": build_id, "provider": "fmp", "dataset": dataset, "lake": curator.lake,
                "table": curator.table, "schema_version": curator.schema_version,
                "curator_version": curator.version,
                "columns": [{"name": c.name, "type": c.type, "nullable": c.nullable} for c in curator.all_columns()],
                "source": {"ingest": ingest, "content_fingerprint": fingerprint, "responses": len(responses)},
                "gate": {"report": f"{ingest}/_gate_report.json", "report_sha256": "0" * 64, "verdict": "PASS",
                         "warnings": 0},
                "approval": {"eligibility_note": "test", "approved_on": "2026-12-22", **approval},
                "rows": sum(f["rows"] for f in files), "files": files,
                "created_utc": retrieved.isoformat(timespec="seconds")}

    root = promote.table_dir(data_root, curator)
    meta = promote.commit_build(root, build_id,
                                lambda tmp: promote._write_tables(curator, stamped, tmp, build_id=build_id), meta_for)
    manifest = promote.snapshot_build(data_root=data_root, curator=curator, build_id=build_id)
    return Path(meta["build_dir"]), manifest["snapshot_id"]


@pytest.fixture
def history(tmp_path):
    """AAPL quarterly. Q2 FY2020 filed LATE (2020-07-24, a Friday) and RESTATED in the re-pull;
    Q3 FY2020 unchanged; an old period whose filing equals its period end (ESTIMATED)."""
    data_root = tmp_path / "data"
    first = promote_build(data_root, "income_statement", {"AAPL": [
        stmt("AAPL", "2020-03-28", "2020-07-24", "Q2", "2020", net=100),
        stmt("AAPL", "2020-06-27", "2020-07-31", "Q3", "2020", net=200),
        stmt("AAPL", "1990-03-31", "1990-03-31", "Q2", "1990", net=5),
    ]}, retrieved=FIRST_PULL, approval=APPROVED)
    second = promote_build(data_root, "income_statement", {"AAPL": [
        stmt("AAPL", "2020-03-28", "2020-07-24", "Q2", "2020", net=90),  # restated
        stmt("AAPL", "2020-06-27", "2020-07-31", "Q3", "2020", net=200),
        stmt("AAPL", "1990-03-31", "1990-03-31", "Q2", "1990", net=5),
    ]}, retrieved=REPULL, approval=APPROVED)
    return data_root / "lake", first, second


def _period(rows, day: date):
    return [r for r in rows if r["period_end"] == day]


SKIP = qf.FundamentalsOptIn(skip_ineligible=True, reason="the 1990 row is estimated")


# ── point in time ────────────────────────────────────────────────────────────
def test_a_row_one_second_after_the_cutoff_is_invisible(history):
    lake, (_, s1), _ = history
    funds = qf.Fundamentals(lake, [s1], opt_in=SKIP)
    available = qf.session_open("US", date(2020, 8, 3))  # Q3 filed Fri 2020-07-31 -> Monday's open
    q3 = date(2020, 6, 27)
    assert _period(funds.as_of("US", "income", "quarter", "AAPL", available - timedelta(seconds=1)), q3) == []
    served = _period(funds.as_of("US", "income", "quarter", "AAPL", available), q3)
    assert [(r["available_at"], r["available_at_quality"]) for r in served] == [(available, "FILED")]
    with pytest.raises(qf.FundamentalsError, match="no time zone"):
        funds.as_of("US", "income", "quarter", "AAPL", datetime(2020, 8, 3, 13, 30))


def test_estimated_is_refused_without_opt_in_and_served_with_it(history):
    lake, (_, s1), _ = history
    strict = qf.Fundamentals(lake, [s1])
    with pytest.raises(qf.IneligibleData, match="ESTIMATED"):
        strict.as_of("US", "income", "quarter", "AAPL", date(2000, 1, 3))
    assert strict.provenance()["refusals"] == {"ESTIMATED": 1}
    opted = qf.Fundamentals(lake, [s1], opt_in=qf.FundamentalsOptIn(qualities=frozenset({"ESTIMATED"}),
                                                                    reason="study of 1990s data"))
    rows = opted.as_of("US", "income", "quarter", "AAPL", date(2000, 1, 3))
    assert [(r["period_end"], r["available_at_quality"]) for r in rows] == [(date(1990, 3, 31), "ESTIMATED")]
    prov = opted.provenance()
    assert prov["opt_in"] == {"qualities": ["ESTIMATED"], "research_only": False, "skip_ineligible": False,
                              "reason": "study of 1990s data"}
    assert prov["permitted_qualities"] == ["ANNOUNCED", "ESTIMATED", "FILED", "FIRST_SEEN"]
    assert prov["snapshots"][0]["snapshot_id"] == s1
    skipping = qf.Fundamentals(lake, [s1], opt_in=SKIP)
    assert skipping.as_of("US", "income", "quarter", "AAPL", date(2000, 1, 3)) == []
    assert skipping.provenance()["refusals"] == {"ESTIMATED": 1}
    with pytest.raises(qf.FundamentalsError, match="reason"):
        qf.FundamentalsOptIn(qualities=frozenset({"ESTIMATED"}))
    with pytest.raises(qf.FundamentalsError, match="unknown"):
        qf.FundamentalsOptIn(qualities=frozenset({"GUESSED"}), reason="x")


def test_research_only_build_is_refused_without_opt_in(tmp_path):
    data_root = tmp_path / "data"
    _, snap = promote_build(data_root, "income_statement_in", {"RELIANCE.NS": [
        stmt("RELIANCE.NS", "2026-09-30", "2026-09-30", "Q2", "2027", currency="INR")]},
        retrieved=FIRST_PULL, approval=RESEARCH)
    with pytest.raises(qf.FundamentalsError, match="not backtest-eligible"):
        qf.Fundamentals(data_root / "lake", [snap])
    funds = qf.Fundamentals(data_root / "lake", [snap],
                            opt_in=qf.FundamentalsOptIn(research_only=True, reason="India research screen"))
    rows = funds.as_of("NSE", "income", "quarter", "RELIANCE", date(2026, 12, 23))
    assert [(r["available_at_quality"], r["instrument_id"]) for r in rows] == [("FIRST_SEEN", RELIANCE)]
    assert rows[0]["available_at"] == qf.session_open("NSE", date(2026, 12, 23))
    snap_prov = funds.provenance()["snapshots"][0]
    assert (snap_prov["trust_state"], snap_prov["backtest_eligible"], snap_prov["eligible"]) == (
        "RESEARCH_ONLY", False, False)
    assert funds.provenance()["opt_in"]["reason"] == "India research screen"


def test_backtest_ineligible_promoted_build_is_refused_too(tmp_path):
    data_root = tmp_path / "data"
    _, snap = promote_build(data_root, "income_statement", {"AAPL": [stmt("AAPL", "2020-06-27", "2020-07-31", "Q3",
                                                                          "2020")]},
                            retrieved=FIRST_PULL, approval={**APPROVED, "backtest_eligible": False})
    with pytest.raises(qf.FundamentalsError, match="not backtest-eligible"):
        qf.Fundamentals(data_root / "lake", [snap])


def test_a_dress_rehearsal_build_is_never_eligible(tmp_path):
    # PROMOTED and backtest_eligible, but approved_by is the rehearsal marker, not a person
    data_root = tmp_path / "data"
    _, snap = promote_build(data_root, "income_statement", {"AAPL": [stmt("AAPL", "2020-06-27", "2020-07-31", "Q3",
                                                                          "2020")]},
                            retrieved=FIRST_PULL, approval={**APPROVED, "approved_by": REHEARSAL_APPROVER})
    with pytest.raises(qf.FundamentalsError, match=r"not backtest-eligible.*dress rehearsal"):
        qf.Fundamentals(data_root / "lake", [snap])
    funds = qf.Fundamentals(data_root / "lake", [snap],
                            opt_in=qf.FundamentalsOptIn(research_only=True, reason="rehearsal smoke test"))
    snap_prov = funds.provenance()["snapshots"][0]
    assert (snap_prov["trust_state"], snap_prov["backtest_eligible"], snap_prov["eligible"], snap_prov["rehearsal"],
            snap_prov["preview"]) == ("PROMOTED", True, False, True, False)
    assert funds.provenance()["opt_in"]["research_only"] is True
    assert funds.provenance()["opt_in"]["reason"] == "rehearsal smoke test"
    assert qf.REHEARSAL_APPROVER == REHEARSAL_APPROVER  # the copy in qe matches the registry's


# ── pinning ──────────────────────────────────────────────────────────────────
def test_a_tampered_file_fails(history):
    lake, (build, s1), _ = history
    funds = qf.Fundamentals(lake, [s1], opt_in=SKIP)
    part = next(build.rglob("part-0.parquet"))
    part.write_bytes(part.read_bytes() + b"x")
    with pytest.raises(PinnedBuildError, match="no longer matches"):
        qf.Fundamentals(lake, [s1])  # at open: the manifest is re-verified
    with pytest.raises(PinnedBuildError, match="no longer matches"):
        funds.as_of("US", "income", "quarter", "AAPL", date(2021, 1, 4))  # after open: every read is hash-checked


def test_unpinned_partial_or_edited_snapshots_fail(history):
    lake, (build, s1), _ = history
    with pytest.raises(PinnedBuildError, match="no snapshot"):
        qf.Fundamentals(lake, [""])
    with pytest.raises(PinnedBuildError, match="unknown snapshot"):
        qf.Fundamentals(lake, ["ds-0000000000000000"])
    with pytest.raises(qf.FundamentalsError, match="pinned twice"):
        qf.Fundamentals(lake, [s1, s1])
    # a snapshot of part of a build is refused: the loader never reads a file the snapshot does not pin
    part = create_snapshot(lake, [build / promote.BUILD_META],
                           {"kind": "provider_build", "build_id": build.name.removeprefix("build=")})
    with pytest.raises(PinnedBuildError, match="does not pin"):
        qf.Fundamentals(lake, [part["snapshot_id"]])


def test_a_manifest_scope_that_disagrees_with_the_build_record_is_refused(history):
    # the snapshot id hashes the files, not the scope, so an edited scope keeps its id: the loader
    # cross-checks the scope against the build's own (hash-pinned) record
    lake, (_, s1), _ = history
    path = lake / "_snapshots" / f"{s1}.json"
    manifest = json.loads(path.read_text())
    manifest["scope"]["trust_state"] = "RESEARCH_ONLY"
    path.write_text(json.dumps(manifest))
    with pytest.raises(qf.FundamentalsError, match="scope says trust"):
        qf.Fundamentals(lake, [s1], opt_in=qf.FundamentalsOptIn(research_only=True, reason="x"))


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


@pytest.mark.parametrize("edit_data_file", [False, True], ids=["build-record", "data-file"])
def test_a_consistent_edit_of_a_snapshot_is_refused(tmp_path, edit_data_file):
    # the reviewer's repro: a RESEARCH_ONLY build made to look PROMOTED by editing its _build.json,
    # rewriting that file's size and hash in the manifest, and flipping the scope to match. Every
    # file then matches the manifest, but the manifest no longer hashes to the snapshot id
    data_root = tmp_path / "data"
    build, snap = promote_build(data_root, "income_statement_in", {"RELIANCE.NS": [
        stmt("RELIANCE.NS", "2026-09-30", "2026-09-30", "Q2", "2027", currency="INR")]},
        retrieved=FIRST_PULL, approval=RESEARCH)
    lake = data_root / "lake"
    manifest_path = lake / "_snapshots" / f"{snap}.json"
    manifest = json.loads(manifest_path.read_text())
    entries = {e["path"]: e for e in manifest["files"]}
    meta_path = build / promote.BUILD_META
    meta = json.loads(meta_path.read_text())
    meta["approval"] |= {"trust_state": "PROMOTED", "backtest_eligible": True}
    if edit_data_file:
        part = next(build.rglob("part-0.parquet"))
        data = part.read_bytes() + b"x"
        part.write_bytes(data)
        rel = str(part.relative_to(build))
        record = next(f for f in meta["files"] if f["path"] == rel)
        record |= {"size": len(data), "sha256": _sha(data)}
        entries[str(part.relative_to(lake))] |= {"size": len(data), "sha256": _sha(data)}
    raw = json.dumps(meta).encode()
    meta_path.write_bytes(raw)
    entries[str(meta_path.relative_to(lake))] |= {"size": len(raw), "sha256": _sha(raw)}
    manifest["scope"] |= {"trust_state": "PROMOTED", "backtest_eligible": True}
    manifest_path.write_text(json.dumps(manifest))
    assert verify_snapshot(lake, manifest) == []  # every file matches the edited manifest
    with pytest.raises(PinnedBuildError, match=f"(hash to ds-[0-9a-f]{{16}}, not {snap}|{snap}: manifest .* does not match its id)"):
        qf.Fundamentals(lake, [snap])
    with pytest.raises(PinnedBuildError, match="hash to"):
        qf.Fundamentals(lake, [snap], opt_in=qf.FundamentalsOptIn(research_only=True, reason="x"), verify=False)


def test_the_recomputed_id_matches_create_snapshot(history):
    lake, (_, s1), (_, s2) = history
    for snap in (s1, s2):
        manifest = json.loads((lake / "_snapshots" / f"{snap}.json").read_text())
        assert snapshot_id_for(manifest["files"]) == snap


# ── revisions ────────────────────────────────────────────────────────────────
def test_revisions_across_two_builds(history):
    lake, (_, s1), (_, s2) = history
    funds = qf.Fundamentals(lake, [s2, s1], opt_in=SKIP)  # pin order does not matter
    q2 = date(2020, 3, 28)

    def at(day):
        return _period(funds.as_of("US", "income", "quarter", "AAPL", day), q2)

    assert at(date(2020, 7, 24)) == []  # filed that day: usable from the next session
    first = at(date(2020, 7, 27))[0]
    assert (first["revision"], first["net_income"], first["available_at_quality"]) == (0, 100.0, "FILED")
    assert at(date(2027, 1, 20))[0]["net_income"] == 100.0  # restatement first seen this day, after the open
    late = at(date(2027, 1, 21))[0]
    assert (late["revision"], late["net_income"], late["available_at_quality"], late["snapshot_id"]) == (
        1, 90.0, "FIRST_SEEN", s2)
    assert late["available_at"] == qf.session_open("US", date(2027, 1, 21))
    unchanged = _period(funds.as_of("US", "income", "quarter", "AAPL", date(2027, 6, 1)), date(2020, 6, 27))
    assert [(r["revision"], r["snapshot_id"]) for r in unchanged] == [(0, s1)]  # the repeat was dropped
    versions = funds.versions("US", "income", "quarter", "AAPL")
    assert [len(v) for v in versions.values()] == [1, 2, 1]


def test_as_of_instrument_and_panel(history):
    lake, (_, s1), (_, s2) = history
    funds = qf.Fundamentals(lake, [s1, s2], opt_in=SKIP)
    assert funds.symbols_for_instrument(AAPL, "US", "income", "quarter") == ["AAPL"]
    by_id = funds.as_of_instrument(AAPL, "US", "income", "quarter", date(2027, 6, 1))
    assert by_id == funds.as_of("US", "income", "quarter", "AAPL", date(2027, 6, 1))
    assert funds.as_of_instrument("NOPE", "US", "income", "quarter", date(2027, 6, 1)) == []
    days = [date(2020, 7, 24), date(2020, 7, 27), date(2020, 8, 3), date(2027, 1, 21)]
    panel = funds.panel("net_income", days, market="US", statement="income", freq="quarter", symbols=["AAPL"])
    assert list(panel.index) == days
    values = panel["AAPL"].tolist()
    assert values[0] != values[0]  # NaN: nothing filed yet (the 1990 row is skipped as ESTIMATED)
    assert values[1:] == [100.0, 200.0, 200.0]  # Q2 from its filing; Q3 (latest period) from its own filing
    with pytest.raises(qf.FundamentalsError, match="core line item"):
        funds.panel("ebitda", days, market="US", statement="income", freq="quarter")


# ── parity with the research loader ──────────────────────────────────────────
def test_declared_schema_and_rules_match_the_research_side():
    assert qf.COLUMN_NAMES == FUNDAMENTALS.column_names()
    assert qf.CORE_LINE_ITEMS == CORE_LINE_ITEMS
    assert qf.SCHEMA_VERSION == FUNDAMENTALS.schema_version
    assert qf.QUALITIES == pit.QUALITIES and qf.ELIGIBLE_BY_DEFAULT == pit.ELIGIBLE_BY_DEFAULT
    for market in ("US", "NSE"):
        for day in (date(2020, 3, 6), date(2020, 3, 9), date(2026, 7, 3)):
            assert qf.session_open(market, day) == pit.session_open(market, day)
        seen = datetime(2027, 1, 22, 23, 30, tzinfo=UTC)  # Friday evening UTC: Saturday in Kolkata
        assert qf.revision_floor(market, seen) == pit.revision_floor(market, seen, WD)


@pytest.mark.parametrize("opt_in", [
    {"skip_ineligible": True, "reason": "skip"},
    {"qualities": frozenset({"ESTIMATED"}), "reason": "estimated"},
])
def test_parity_with_the_research_loader(history, opt_in):
    lake, (b1, s1), (b2, s2) = history
    ours = qf.Fundamentals(lake, [s1, s2], opt_in=qf.FundamentalsOptIn(**opt_in))
    theirs = fl.FundamentalsLoader([b1, b2], opt_in=fl.OptIn(**opt_in))
    assert ours.file_keys() == theirs.file_keys()
    days = [date(1990, 6, 1), date(2000, 1, 3), date(2020, 7, 24), date(2020, 7, 27), date(2020, 8, 3),
            date(2027, 1, 20), date(2027, 1, 21), datetime(2020, 8, 3, 13, 29, 59, tzinfo=UTC)]
    for day in days:
        a = ours.as_of("US", "income", "quarter", "AAPL", day)
        b = theirs.as_of("US", "income", "quarter", "AAPL", day)
        assert [{k: v for k, v in r.items() if k != "snapshot_id"} for r in a] == b, day
    assert dict(ours.refusals) == dict(theirs.refusals)


def test_parity_on_a_strict_load_raises_alike(history):
    lake, (b1, s1), (b2, s2) = history
    ours, theirs = qf.Fundamentals(lake, [s1, s2]), fl.FundamentalsLoader([b1, b2])
    for day in (date(2020, 8, 3), date(2027, 2, 1)):
        with pytest.raises(qf.IneligibleData):
            ours.as_of("US", "income", "quarter", "AAPL", day)
        with pytest.raises(fl.IneligibleData):
            theirs.as_of("US", "income", "quarter", "AAPL", day)
    assert dict(ours.refusals) == dict(theirs.refusals) == {"ESTIMATED": 2}


# ── boundary ─────────────────────────────────────────────────────────────────
NEW_MODULES = [REPO / "qe" / "data" / name for name in ("fundamentals.py", "universe.py", "pinned_build.py")]
BANNED_TOP = {"services", "backtesting", "shared", "ai_engine", "alpha_engine", "data_ingestion", "execution_engine",
              "risk_engine", "strategy_engine", "monitoring_agent", "qe.ai", "socket", "subprocess", "requests",
              "urllib", "httpx", "boto3", "botocore"}


@pytest.mark.parametrize("path", NEW_MODULES, ids=lambda p: p.name)
def test_new_qe_modules_import_no_research_or_network_code(path):
    for node in ast.walk(ast.parse(path.read_text())):
        names = []
        if isinstance(node, ast.Import):
            names = [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            names = [node.module or ""]
        for name in names:
            assert name.split(".")[0] not in BANNED_TOP and not name.startswith("qe.ai"), f"{path.name}: {name}"
            if name.startswith("qe."):
                assert name in {"qe.data.snapshot", "qe.data.pinned_build"}, f"{path.name}: {name}"
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == "os":
            assert node.attr in {"stat"}, f"{path.name}: os.{node.attr}"


def test_fresh_interpreter_import_pulls_in_no_research_code():
    code = ("import sys\nimport qe.data.fundamentals, qe.data.universe\n"
            "bad = sorted(m for m in sys.modules if m.split('.')[0] in "
            "{'backtesting', 'services', 'strategy_engine', 'shared'} or m.startswith('qe.ai'))\nprint(','.join(bad))")
    out = subprocess.run([sys.executable, "-c", code], cwd=REPO, capture_output=True, text=True, check=True)
    assert out.stdout.strip() == ""


def test_nothing_in_the_engine_strategies_or_configs_uses_the_new_loaders():
    used = []
    for path in (REPO / "qe").rglob("*.py"):
        if path in NEW_MODULES or "__pycache__" in path.parts:
            continue
        text = path.read_text()
        if "qe.data.fundamentals" in text or "qe.data.universe" in text or "qe.data.pinned_build" in text:
            used.append(str(path.relative_to(REPO)))
    assert used == []
