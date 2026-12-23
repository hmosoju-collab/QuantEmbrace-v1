"""Tests for the ``profile_bulk`` curator: FMP's bulk profile list -> lake/reference/fmp_profiles
(story E12-S1, part 1).

What is proven:
    * the mapping: our column names, FMP's current values (price, market cap …) not carried
    * an ISIN that fails the check digit is not trusted, and what FMP sent is still kept
    * an empty value is null; a flag is a bool only when FMP said exactly true or false
    * a symbol that appears twice refuses the whole build
    * the registered curator goes through the real gate: refused without approval, built
      into a new directory with approval, and the result is what the instrument master's
      enrichment reads — the same profiles a preview of the quarantine ingest gives

Offline — a scripted transport and temp directories. Nothing here contacts FMP, reads a
real key, or touches the real lake, quarantine area or registry.

Run:  python -m pytest tests/backtest/test_fmp_profile_curator.py -q
"""

from __future__ import annotations

import csv
from datetime import UTC, date, datetime, timedelta
import hashlib
import io
import json
from pathlib import Path
import sys

import pytest

_REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_REPO / "services"))

from backtesting import instrument_enrichment as enr  # noqa: E402
from backtesting.providers import fmp  # noqa: E402
from backtesting.providers.fmp import curators  # noqa: E402
from backtesting.providers.promote import BUILD_META, PROVENANCE_COLUMNS, verify_build  # noqa: E402
from backtesting.providers.registry import PromotionRefused, RegistryError  # noqa: E402
from backtesting.providers.transport import RawResponse  # noqa: E402
from backtesting.providers.validate import REPORT_JSON, LandedResponse, parse_records  # noqa: E402

KEY = "CURATOR-TEST-KEY-0123456789"
DAY = date(2026, 12, 21)
RETRIEVED = datetime(2026, 12, 21, 22, 27, 48, tzinfo=UTC)
REF = "quarantine/fmp/dataset=profile_bulk/ingest_date=2026-12-21"
# The header FMP's profile-bulk returns (docs/fmp/05; Wave 1, 2026-12-21).
HEADER = ("symbol,price,marketCap,beta,lastDividend,range,change,changePercentage,volume,averageVolume,"
          "companyName,currency,cik,isin,cusip,exchangeFullName,exchange,industry,website,description,ceo,"
          "sector,country,fullTimeEmployees,phone,address,city,state,zip,image,ipoDate,defaultImage,isEtf,"
          "isActivelyTrading,isAdr,isFund").split(",")
OURS = [c.name for c in curators.PROFILE_COLUMNS]


def _record(symbol: str, **fields: str) -> dict[str, str]:
    """One CSV record as FMP sends it: every value a string, "" where it has nothing."""
    base = {"price": "1402.5", "marketCap": "18979000000000", "beta": "0.21", "volume": "9123456",
            "description": "A company, described at length.", "address": "Maker Chambers IV",
            "isEtf": "false", "isActivelyTrading": "true", "isAdr": "false", "isFund": "false"}
    unknown = set(fields) - set(HEADER)
    assert not unknown, unknown
    return dict.fromkeys(HEADER, "") | base | {"symbol": symbol} | fields


RELIANCE = _record("RELIANCE.NS", companyName="Reliance Industries Limited", currency="INR", isin="INE002A01018",
                   exchangeFullName="National Stock Exchange of India", exchange="NSE", industry="Oil & Gas Refining",
                   sector="Energy", country="IN", ipoDate="1995-11-29")
AAPL = _record("AAPL", companyName="Apple Inc.", currency="USD", cik="0000320193", isin="US0378331005",
               cusip="037833100", exchangeFullName="NASDAQ Global Select", exchange="NASDAQ",
               industry="Consumer Electronics", sector="Technology", country="US", ipoDate="1980-12-12")
SPY = _record("SPY", companyName="SPDR S&P 500 ETF Trust", currency="USD", isin="US78462F1030", exchange="AMEX",
              country="US", ipoDate="1993-01-29", isEtf="true", isFund="true")


def _csv(records: list[dict[str, str]]) -> bytes:
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(HEADER)
    for record in records:
        writer.writerow([record[name] for name in HEADER])
    return out.getvalue().encode()


def _landed(records: list[dict[str, str]], part: int = 0) -> LandedResponse:
    request_hash = hashlib.sha256(f"part-{part}".encode()).hexdigest()
    return LandedResponse(request_hash, {"part": part}, RETRIEVED + timedelta(seconds=part),
                          f"{REF}#{request_hash}", tuple(parse_records(_csv(records), "csv")))


def _rows(*parts: list[dict[str, str]]) -> dict[str, dict]:
    produced = curators.curate_profiles(_landed(records, part) for part, records in enumerate(parts))
    assert list(produced) == [curators.PROFILES_FILE]
    return {row["fmp_symbol"]: row for row in produced[curators.PROFILES_FILE]}


# ── the mapping ──────────────────────────────────────────────────────────────
def test_profile_is_mapped_to_our_columns_and_current_values_are_not_carried():
    rows = _rows([RELIANCE, AAPL], [SPY])
    assert list(rows) == ["AAPL", "RELIANCE.NS", "SPY"]  # one file, ordered by symbol across parts
    rel = rows["RELIANCE.NS"]
    assert set(rel) == {*OURS, "raw_ref", "retrieved_at"}
    assert {k: rel[k] for k in OURS} == {
        "fmp_symbol": "RELIANCE.NS", "isin": "INE002A01018", "isin_as_given": "INE002A01018",
        "company_name": "Reliance Industries Limited", "exchange": "NSE",
        "exchange_full_name": "National Stock Exchange of India", "currency": "INR", "country": "IN",
        "sector": "Energy", "industry": "Oil & Gas Refining", "ipo_date": date(1995, 11, 29),
        "is_etf": False, "is_fund": False, "is_adr": False, "is_actively_trading": True,
        "cik": None, "cusip": None}
    assert (rows["AAPL"]["cik"], rows["AAPL"]["cusip"]) == ("0000320193", "037833100")  # text, leading zeros kept
    assert (rows["SPY"]["is_etf"], rows["SPY"]["is_fund"], rows["SPY"]["sector"]) == (True, True, None)
    # each row cites the response it came from
    assert rel["raw_ref"] == _landed([], 0).raw_ref and rows["SPY"]["raw_ref"] == _landed([], 1).raw_ref
    assert rel["retrieved_at"] == RETRIEVED and rows["SPY"]["retrieved_at"] == RETRIEVED + timedelta(seconds=1)
    # provider field names and current values stay out of the table
    carried = "".join(OURS).lower()
    for theirs in ("price", "marketcap", "beta", "volume", "description", "address", "range", "ceo", "website"):
        assert theirs not in carried
    assert not any(any(ch.isupper() for ch in name) for name in OURS)


@pytest.mark.parametrize(("sent", "isin"), [
    ("INE002A01018", "INE002A01018"),
    ("INE002A01019", None),  # wrong check digit
    ("ine002a01018", None),  # not the ISIN format as sent: not repaired, not trusted
    (" INE002A01018", None),
    ("N/A", None),
    ("US0378331005", "US0378331005"),
])
def test_isin_is_kept_only_when_it_passes_the_check_and_what_fmp_sent_is_never_lost(sent, isin):
    row = _rows([RELIANCE | {"isin": sent}])["RELIANCE.NS"]
    assert (row["isin"], row["isin_as_given"]) == (isin, sent)


def test_empty_values_become_null_and_a_bad_date_is_not_guessed():
    bare = _rows([_record("BARE.BO", isin="", ipoDate="", companyName="   ")])["BARE.BO"]
    assert (bare["isin"], bare["isin_as_given"], bare["ipo_date"], bare["company_name"]) == (None, None, None, None)
    for name in ("exchange", "exchange_full_name", "currency", "country", "sector", "industry", "cik", "cusip"):
        assert bare[name] is None, name
    assert "" not in bare.values()
    for sent in ("13/01/1978", "2024-02-30", "20240101", "2024-1-5", "soon"):
        assert _rows([RELIANCE | {"ipoDate": sent}])["RELIANCE.NS"]["ipo_date"] is None, sent
    # a column FMP stops sending is null, not an error here: the gate reports missing fields
    short = LandedResponse("0" * 64, {"part": 0}, RETRIEVED, f"{REF}#{'0' * 64}",
                           ({"symbol": "ONLY.NS", "isin": "INE009A01021"},))
    row = curators.curate_profiles([short])[curators.PROFILES_FILE][0]
    assert (row["fmp_symbol"], row["isin"], row["sector"], row["is_etf"], row["ipo_date"]) == \
        ("ONLY.NS", "INE009A01021", None, None, None)


@pytest.mark.parametrize(("sent", "flag"), [
    ("true", True), ("false", False), ("", None), ("True", None), ("FALSE", None), ("1", None), ("yes", None),
])
def test_a_flag_is_a_bool_only_when_fmp_said_true_or_false(sent, flag):
    row = _rows([RELIANCE | {"isEtf": sent, "isFund": sent, "isAdr": sent, "isActivelyTrading": sent}])["RELIANCE.NS"]
    assert [row[n] for n in ("is_etf", "is_fund", "is_adr", "is_actively_trading")] == [flag] * 4


def test_json_booleans_are_accepted_as_they_are():
    resp = LandedResponse("1" * 64, {"part": 0}, RETRIEVED, f"{REF}#{'1' * 64}",
                          ({"symbol": "J.NS", "isEtf": True, "isFund": False, "isAdr": None},))
    row = curators.curate_profiles([resp])[curators.PROFILES_FILE][0]
    assert (row["is_etf"], row["is_fund"], row["is_adr"], row["is_actively_trading"]) == (True, False, None, None)


def test_a_symbol_that_appears_twice_refuses_the_whole_build():
    with pytest.raises(PromotionRefused, match=r"'RELIANCE\.NS' appears twice"):
        _rows([RELIANCE, AAPL, RELIANCE])  # within one part
    with pytest.raises(PromotionRefused, match="'AAPL' appears twice"):
        _rows([RELIANCE, AAPL], [SPY, AAPL | {"isin": ""}])  # across parts, even when the rows differ
    with pytest.raises(PromotionRefused, match="a profile has no symbol"):
        _rows([RELIANCE, _record("")])


def test_curator_is_registered_for_profile_bulk_with_its_declared_table():
    curator = fmp.CURATORS["profile_bulk"]
    assert curator is curators.PROFILES
    curator.check()
    assert (curator.dataset, curator.lake, curator.table, curator.schema_version, curator.version) == \
        ("profile_bulk", "lake", "reference/fmp_profiles", 1, "1")
    assert OURS == ["fmp_symbol", "isin", "isin_as_given", "company_name", "exchange", "exchange_full_name",
                    "currency", "country", "sector", "industry", "ipo_date", "is_etf", "is_fund", "is_adr",
                    "is_actively_trading", "cik", "cusip"]
    types = {c.name: (c.type, c.nullable) for c in curator.columns}
    assert types["fmp_symbol"] == ("string", False) and types["ipo_date"] == ("date", True)
    assert {types[n] for n in ("is_etf", "is_fund", "is_adr", "is_actively_trading")} == {("bool", True)}
    assert "profile_bulk" in fmp.load_fmp_catalog()


# ── through the real gate ────────────────────────────────────────────────────
class FakeBulk:
    """A scripted profile-bulk: CSV in parts; the list ends with HTTP 400, as FMP's does."""

    auth = "header"

    def __init__(self, parts: list[list[dict[str, str]]]):
        self.parts = parts

    def get(self, path, params, cap):
        assert path == "profile-bulk"
        if params["part"] >= len(self.parts):
            return RawResponse(400, {}, b"Query Error: Invalid or missing query parameter - part", 54, False, 0.0)
        body = _csv(self.parts[params["part"]])
        return RawResponse(200, {}, body, len(body), False, 0.0)


class Env:
    def __init__(self, tmp_path: Path, parts: list[list[dict[str, str]]]):
        self.tmp, self.data = tmp_path, tmp_path / "data"
        self.registry = tmp_path / "governance" / "fmp-datasets.toml"
        self.transport = FakeBulk(parts)

    def adapter(self) -> fmp.FmpAdapter:  # the REAL curator registry is used
        return fmp.FmpAdapter(landing_root=self.data / "quarantine" / "fmp", data_root=self.data,
                              registry_path=self.registry, ledger_path=self.tmp / "governance" / "usage.jsonl",
                              transport=self.transport, secret_for_redaction=KEY, pace_s=0.0, sleep=lambda _s: None)

    def validated(self) -> tuple[Path, dict]:
        adapter = self.adapter()
        ingest_dir = adapter.ingest_dir("profile_bulk", DAY)
        adapter.fetch(adapter.plan("profile_bulk", {"sets": {}}), ingest_dir)
        return ingest_dir, adapter.validate("profile_bulk", ingest_dir)

    def approve(self, report: dict, state: str = "PROMOTED") -> None:
        self.registry.parent.mkdir(parents=True, exist_ok=True)
        self.registry.write_text("\n".join([
            'schema_version = 1\nprovider = "fmp"\n', "[datasets.profile_bulk]", f'trust_state = "{state}"',
            f"backtest_eligible = {'true' if state == 'PROMOTED' else 'false'}",
            f'eligibility_note = "{"" if state == "PROMOTED" else "research only"}"',
            f'gate_report = "{report["ingest"]}/{REPORT_JSON}"', f'gate_report_sha256 = "{report["report_sha256"]}"',
            'approved_by = "Test Operator"', "approved_on = 2026-12-22"]) + "\n")


def _tree(root: Path) -> dict[str, str]:
    return {str(p.relative_to(root)): (hashlib.sha256(p.read_bytes()).hexdigest() if p.is_file() else "<dir>")
            for p in sorted(root.rglob("*"))} if root.exists() else {}


def test_promote_is_refused_without_approval_and_builds_the_profiles_table_with_it(tmp_path):
    pq = pytest.importorskip("pyarrow.parquet")
    bad_isin = _record("BADISIN.BO", isin="INE002A01019", exchange="BSE", companyName="Bad Check Digit Limited")
    env = Env(tmp_path, [[RELIANCE, AAPL], [SPY, bad_isin, _record("NOISIN.NS", exchange="NSE")]])
    ingest_dir, report = env.validated()
    assert report["verdict"] == "PASS", report["findings"]
    assert report["ingest"] == REF and report["counts"]["rows"] == 5
    raw_before = _tree(ingest_dir)

    # no registry entry, then an entry that is not an approval: refused, nothing written
    with pytest.raises(RegistryError):
        env.adapter().promote("profile_bulk", ingest_dir)
    env.approve(report, state="VALIDATED")
    with pytest.raises(PromotionRefused):
        env.adapter().promote("profile_bulk", ingest_dir)
    assert not (env.data / "lake").exists()
    with pytest.raises(enr.InstrumentMasterError, match="no promoted build of lake/reference/fmp_profiles"):
        enr.load_profiles(env.data, enr.PromotedProfiles())

    env.approve(report)
    build = env.adapter().promote("profile_bulk", ingest_dir)
    build_dir = Path(build["build_dir"])
    assert build["already_existed"] is False and build["rows"] == 5
    assert build_dir == env.data / "lake" / "reference" / "fmp_profiles" / f"build={build['build_id']}"
    assert sorted(p.name for p in build_dir.iterdir()) == [BUILD_META, "part-0.parquet"]
    assert verify_build(build_dir) == [] and _tree(ingest_dir) == raw_before  # raw is never moved or changed

    table = pq.read_table(build_dir / "part-0.parquet", partitioning=None)
    assert table.column_names == [*OURS, *(c.name for c in PROVENANCE_COLUMNS)]
    rows = {r["fmp_symbol"]: r for r in table.to_pylist()}
    assert list(rows) == ["AAPL", "BADISIN.BO", "NOISIN.NS", "RELIANCE.NS", "SPY"]
    assert (rows["BADISIN.BO"]["isin"], rows["BADISIN.BO"]["isin_as_given"]) == (None, "INE002A01019")
    assert (rows["NOISIN.NS"]["isin"], rows["NOISIN.NS"]["isin_as_given"]) == (None, None)
    assert (rows["RELIANCE.NS"]["ipo_date"], rows["SPY"]["is_etf"], rows["AAPL"]["is_etf"]) == (date(1995, 11, 29), True, False)
    manifest = {r["request_hash"]: r for r in map(json.loads, (ingest_dir / "_manifest.jsonl").read_text().splitlines())}
    for row in rows.values():
        assert (row["provider"], row["provider_dataset"], row["schema_version"]) == ("fmp", "profile_bulk", 1)
        ref, _, request_hash = row["raw_ref"].partition("#")
        assert ref == REF and (ingest_dir / manifest[request_hash]["body_file"]).is_file()
        assert row["retrieved_at"].utcoffset() == timedelta(0)
    assert manifest[rows["SPY"]["raw_ref"].partition("#")[2]]["params"] == {"part": 1}

    again = env.adapter().promote("profile_bulk", ingest_dir)  # the same ingest: the same build, nothing written
    assert again["already_existed"] is True and again["build_id"] == build["build_id"]

    # what the instrument master's enrichment reads from the build, and from a preview of the same ingest
    promoted = enr.load_profiles(env.data, enr.PromotedProfiles())
    assert promoted.preview is False and len(promoted.profiles) == 5
    assert promoted.record["build_id"] == build["build_id"] and promoted.record["table"] == "lake/reference/fmp_profiles"
    meta = json.loads((build_dir / BUILD_META).read_text())
    assert promoted.record["gate"] == meta["gate"] and promoted.record["approval"] == meta["approval"]
    assert promoted.record["approval"]["approved_by"] == "Test Operator"
    before = _tree(env.data)
    preview = enr.load_profiles(env.data, enr.PreviewProfiles(DAY))
    assert preview.preview is True and preview.record["approval"] is None
    assert preview.record["gate_report_verdict"] == "PASS" and preview.record["ingest"] == REF
    assert preview.profiles == promoted.profiles and _tree(env.data) == before  # same curator, nothing written
    by_symbol = {p.fmp_symbol: p for p in promoted.profiles}
    assert by_symbol["BADISIN.BO"].isin is None and by_symbol["AAPL"].exchange == "NASDAQ"
    assert by_symbol["SPY"].raw_ref == rows["SPY"]["raw_ref"] and by_symbol["SPY"].retrieved_at == rows["SPY"]["retrieved_at"]


def test_a_duplicate_symbol_in_the_ingest_stops_promotion_with_nothing_written(tmp_path):
    pytest.importorskip("pyarrow")
    env = Env(tmp_path, [[RELIANCE, AAPL], [SPY, RELIANCE]])
    ingest_dir, report = env.validated()
    env.approve(report)
    with pytest.raises(PromotionRefused, match=r"'RELIANCE\.NS' appears twice"):
        env.adapter().promote("profile_bulk", ingest_dir)
    assert not (env.data / "lake").exists()
    with pytest.raises(PromotionRefused, match="appears twice"):  # the preview refuses the same way
        enr.load_profiles(env.data, enr.PreviewProfiles(DAY))
