"""``scripts/backtest/sec_restatement_check.py``: FMP's US statements against SEC first-filed values.

Everything runs on fixture company facts and a miniature lake in ``tmp_path``. No test touches the
network, the repository's .env or ``backtest-data/``: the opener is a fake, the environment is
cleared of SEC_USER_AGENT and every run names a fake ``--env-file``.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
import gzip
import hashlib
import importlib.util
import json
import logging
from pathlib import Path
import sys

import pytest

_SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "backtest" / "sec_restatement_check.py"
UA = "Example Org research@example.invalid"
CIK, CIK_404 = 1234567, 7654321


@pytest.fixture(scope="module")
def sec():
    spec = importlib.util.spec_from_file_location("sec_restatement_check", _SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules["sec_restatement_check"] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture(autouse=True)
def _no_real_ua(monkeypatch):
    monkeypatch.delenv("SEC_USER_AGENT", raising=False)


# ── fixture company facts ────────────────────────────────────────────────────
# Example Corp, fiscal year ending late September (52 weeks).
FY09 = ("2008-09-28", "2009-09-26")
FY18 = ("2017-10-01", "2018-09-29")
FY19 = ("2018-09-30", "2019-09-28")
FY20 = ("2019-09-29", "2020-09-26")
Q1_20 = ("2019-09-29", "2019-12-28")
Q2_20 = ("2019-12-29", "2020-03-28")
H1_20 = ("2019-09-29", "2020-03-28")  # six-month year-to-date: never a quarter
FILINGS = {  # accn -> (form, filed, fy, fp)
    "A11": ("10-K", "2011-10-26", 2011, "FY"), "A18": ("10-K", "2018-11-02", 2018, "FY"),
    "A19": ("10-K", "2019-11-01", 2019, "FY"), "A20": ("10-K", "2020-10-30", 2020, "FY"),
    "A21": ("10-K", "2021-10-29", 2021, "FY"), "Q120": ("10-Q", "2020-01-30", 2020, "Q1"),
    "Q220": ("10-Q", "2020-04-30", 2020, "Q2"),
}


def _fact(period, val, accn):
    form, filed, fy, fp = FILINGS[accn]
    out = {"end": period[1] if isinstance(period, tuple) else period, "val": val, "accn": accn, "fy": fy, "fp": fp,
           "form": form, "filed": filed}
    if isinstance(period, tuple):
        out["start"] = period[0]
    return out


def companyfacts() -> dict:
    usd = lambda *facts: {"units": {"USD": list(facts)}}  # noqa: E731
    return {"cik": CIK, "entityName": "Example Corp", "facts": {
        "dei": {"EntityCommonStockSharesOutstanding": {"units": {"shares": []}}},
        "us-gaap": {
            "SalesRevenueNet": usd(_fact(FY18, 90, "A18")),
            "RevenueFromContractWithCustomerExcludingAssessedTax": usd(
                _fact(FY18, 95, "A19"),                       # tag switch + restated comparative
                _fact(FY19, 100, "A19"), _fact(FY19, 100, "A20"),
                _fact(FY20, 200, "A20"), _fact(FY20, 210, "A21"),  # restated a year later
                _fact(Q1_20, 50, "Q120"), _fact(Q2_20, 60, "Q220"), _fact(H1_20, 110, "Q220"),
                _fact(FY09, 70, "A11")),                      # first seen two years late: a comparative
            "Revenues": usd(_fact(FY19, 999, "A19")),         # a sub-total; the contract tag outranks it
            "NetIncomeLoss": usd(_fact(FY20, 20, "A20"), _fact(FY20, 25, "A21")),
            "OperatingIncomeLoss": usd(_fact(FY20, 30, "A20")),
            "EarningsPerShareDiluted": {"units": {"USD/shares": [_fact(FY19, 4.0, "A19")]}},
            "Assets": usd(_fact("2019-09-28", 1000, "A19"), _fact("2019-09-28", 1000, "A20")),
            "PaymentsToAcquirePropertyPlantAndEquipment": usd(_fact(FY19, 12, "A19")),
        }}}


# ── a miniature lake ─────────────────────────────────────────────────────────
def _row(fy, fp, end, filing, **items):
    end_d, filing_d = date.fromisoformat(end), date.fromisoformat(filing) if filing else None
    avail = datetime.combine((filing_d or end_d) + timedelta(days=1), datetime.min.time(), UTC) + timedelta(hours=14, minutes=30)
    return {"symbol": "X", "fiscal_year": fy, "fiscal_period": fp, "period_end": end_d, "reported_currency": "USD",
            "filing_date": filing_d, "available_at": avail, "available_at_quality": "FILED" if filing_d else "ESTIMATED",
            "extra": json.dumps({"cik": f"{CIK:010d}"}), **items}


INCOME = ("revenue", "gross_profit", "operating_income", "net_income", "eps_diluted")


def _income(fy, fp, end, filing, **v):
    return _row(fy, fp, end, filing, **{k: v.get(k) for k in INCOME})


LAKE_ROWS = {
    ("income", "annual", "EXCO"): [
        _income(2005, "FY", "2005-09-24", "2005-12-01", revenue=10.0),  # before XBRL: skipped
        _income(2009, "FY", "2009-09-26", "2009-10-27", revenue=70.0),
        _income(2018, "FY", "2018-09-29", "2018-11-02", revenue=95.0),
        _income(2019, "FY", "2019-09-28", "2019-11-01", revenue=100.0, gross_profit=40.0, eps_diluted=1.0),
        _income(2020, "FY", "2020-09-26", "2020-10-30", revenue=210.0, operating_income=33.0, net_income=25.0)],
    ("income", "quarter", "EXCO"): [
        _income(2020, "Q1", "2019-12-28", "2020-01-30", revenue=50.0),
        _income(2020, "Q2", "2020-03-28", "2020-04-30", revenue=60.0)],
    ("balance", "annual", "EXCO"): [
        _row(2019, "FY", "2019-09-28", "2019-11-01", total_assets=1000.0, total_debt=5.0, shareholders_equity=None)],
    ("cashflow", "annual", "EXCO"): [
        _row(2019, "FY", "2019-09-28", "2019-11-01", operating_cash_flow=5.0, capex=-12.0)],
    ("income", "annual", "EXTW"): [_income(2019, "FY", "2019-12-31", "2020-02-20", revenue=1.0)],
}
DATASETS = {"income": "income_statement", "balance": "balance_sheet_statement", "cashflow": "cash_flow_statement"}


def make_lake(tmp: Path, sec) -> dict[str, Path]:
    import pyarrow as pa
    import pyarrow.parquet as pq

    paths = {}
    for statement, dataset in DATASETS.items():
        build = tmp / "lake" / f"dataset={dataset}" / f"build={statement}0001"
        files = []
        for (st, freq, symbol), rows in LAKE_ROWS.items():
            if st != statement:
                continue
            rel = sec.file_rel(statement, freq, symbol)
            (build / rel).parent.mkdir(parents=True, exist_ok=True)
            pq.write_table(pa.Table.from_pylist([{**r, "symbol": symbol} for r in rows]), build / rel)
            data = (build / rel).read_bytes()
            files.append({"path": rel, "rows": len(rows), "size": len(data), "sha256": hashlib.sha256(data).hexdigest()})
        build.mkdir(parents=True, exist_ok=True)
        (build / "_build.json").write_text(json.dumps({
            "build_id": f"{statement}0001", "dataset": dataset, "created_utc": "2026-12-22T00:00:00+00:00",
            "approval": {"backtest_eligible": False, "trust_state": "PROMOTED"}, "files": files}))
        paths[statement] = build
    prof = tmp / "lake" / "fmp_profiles" / "build=p1"
    prof.mkdir(parents=True)
    pq.write_table(pa.Table.from_pylist([
        {"fmp_symbol": "EXCO", "sector": "Technology", "cik": f"{CIK:010d}", "is_etf": False, "is_fund": False, "country": "US"},
        {"fmp_symbol": "EXTW", "sector": "Energy", "cik": f"{CIK_404:010d}", "is_etf": False, "is_fund": False, "country": "US"},
    ]), prof / "part-0.parquet")
    paths["profiles"] = prof
    return paths


def run_args(tmp: Path, lake: dict[str, Path], *extra: str) -> list[str]:
    env = tmp / "fake.env"
    if not env.exists():
        env.write_text("OTHER_VAR=1\n")
    return ["run", "--symbols", "EXCO,EXTW", "--income-build", str(lake["income"]),
            "--balance-build", str(lake["balance"]), "--cashflow-build", str(lake["cashflow"]),
            "--profiles-build", str(lake["profiles"]), "--cache-root", str(tmp / "cache"),
            "--out-dir", str(tmp / "out"), "--env-file", str(env), *extra]


class FakeSec:
    """Serves the fixture company facts; 404 for anything else. Records every call."""

    def __init__(self, statuses=None):
        self.calls: list[tuple[str, dict]] = []
        self.statuses = statuses or {}

    def __call__(self, url, headers):
        self.calls.append((url, dict(headers)))
        if url in self.statuses:
            return self.statuses[url], b""
        if url.endswith(f"CIK{CIK:010d}.json"):
            return 200, json.dumps(companyfacts()).encode()
        return 404, b""


class FakeClock:
    def __init__(self):
        self.now, self.sleeps = 100.0, []

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.now += seconds


def _all_text(root: Path) -> str:
    out = []
    for p in root.rglob("*"):
        if p.is_file():
            data = p.read_bytes()
            out.append((gzip.decompress(data) if data[:2] == b"\x1f\x8b" else data).decode("utf-8", "replace"))
    return "\n".join(out)


# ── classification: one value against SEC's observations ────────────────────
def _obs(sec, item, period_end, freq="annual", instant=False):
    return sec.CompanyFacts(companyfacts()).observations(item, unit="USD/shares" if item == "eps_diluted" else "USD",
                                                         freq=freq, period_end=date.fromisoformat(period_end),
                                                         instant=instant)


def _classify(sec, item, value, period_end, filing, freq="annual", instant=False):
    return sec.classify(item, value, _obs(sec, item, period_end, freq, instant), freq=freq,
                        period_end=date.fromisoformat(period_end), fmp_date=date.fromisoformat(filing))


def test_fmp_equal_to_the_original_is_ok(sec):
    res = _classify(sec, "revenue", 100.0, "2019-09-28", "2019-11-01")
    assert res.cls == sec.OK and not res.restated
    assert res.original.accn == "A19" and res.original.tag == "revenuefromcontractwithcustomerexcludingassessedtax"


def test_fmp_equal_to_a_later_restatement_is_lookahead(sec):
    res = _classify(sec, "revenue", 210.0, "2020-09-26", "2020-10-30")
    assert res.cls == sec.LOOKAHEAD and res.restated
    assert (res.original.value, res.original.filed) == (200.0, date(2020, 10, 30))
    assert (res.first_match.value, res.first_match.filed) == (210.0, date(2021, 10, 29))
    # the original value under the same filing date would have been fine
    assert _classify(sec, "revenue", 200.0, "2020-09-26", "2020-10-30").cls == sec.OK


def test_a_later_value_dated_on_or_after_its_filing_is_not_lookahead(sec):
    assert _classify(sec, "net_income", 25.0, "2020-09-26", "2021-10-29").cls == sec.DATED
    assert _classify(sec, "net_income", 25.0, "2020-09-26", "2020-10-30").cls == sec.LOOKAHEAD


def test_neither_value_is_definition_other_and_split_is_named(sec):
    assert _classify(sec, "operating_income", 33.0, "2020-09-26", "2020-10-30").cls == sec.OTHER
    assert _classify(sec, "eps_diluted", 1.0, "2019-09-28", "2019-11-01").cls == sec.SPLIT  # 4.0 / 1.0
    assert _classify(sec, "eps_diluted", 1.7, "2019-09-28", "2019-11-01").cls == sec.OTHER


def test_missing_tag_and_missing_fmp_value(sec):
    assert _classify(sec, "gross_profit", 40.0, "2019-09-28", "2019-11-01").cls == sec.NO_SEC
    assert _classify(sec, "revenue", None, "2019-09-28", "2019-11-01").cls == sec.NO_FMP
    empty = sec.CompanyFacts({"cik": 1, "facts": {}})
    assert empty.observations("revenue", unit="USD", freq="annual", period_end=date(2019, 9, 28), instant=False) == []


def test_alignment_is_by_period_dates_not_fy_labels(sec):
    # FY2019 appears in the FY2019 10-K (fy=2019) and again in the FY2020 10-K (fy=2020): one period, two filings.
    obs = _obs(sec, "revenue", "2019-09-28")
    assert [(o.accn, o.value) for o in obs] == [("A19", 100.0), ("A20", 100.0)]
    # the FY2020 10-K's fy=2020 label never pulls its FY2020 value into FY2019
    assert all(o.end == date(2019, 9, 28) for o in obs)
    # within one filing the contract tag outranks the "Revenues" sub-total (999)
    assert 999.0 not in {o.value for o in obs}
    # an end date a day off still aligns
    assert [o.accn for o in _obs(sec, "revenue", "2019-09-29")] == ["A19", "A20"]
    # a different fiscal year does not
    assert _obs(sec, "revenue", "2019-06-29") == []


def test_quarters_ignore_year_to_date_facts(sec):
    q2 = _obs(sec, "revenue", "2020-03-28", freq="quarter")
    assert [o.value for o in q2] == [60.0]  # not the 6-month 110
    assert [o.value for o in _obs(sec, "revenue", "2020-03-28", freq="annual")] == []
    assert _classify(sec, "revenue", 110.0, "2020-03-28", "2020-04-30", freq="quarter").cls == sec.OTHER


def test_balance_items_match_instants_only(sec):
    obs = _obs(sec, "total_assets", "2019-09-28", instant=True)
    assert [o.value for o in obs] == [1000.0, 1000.0] and all(o.start is None for o in obs)
    assert _obs(sec, "total_assets", "2019-09-28", instant=False) == []


def test_tag_switch_keeps_one_history(sec):
    obs = _obs(sec, "revenue", "2018-09-29")
    assert [(o.tag, o.value) for o in obs] == [("salesrevenuenet", 90.0),
                                               ("revenuefromcontractwithcustomerexcludingassessedtax", 95.0)]
    assert _classify(sec, "revenue", 90.0, "2018-09-29", "2018-11-02").cls == sec.OK
    assert _classify(sec, "revenue", 95.0, "2018-09-29", "2018-11-02").cls == sec.LOOKAHEAD


def test_a_late_first_value_is_not_an_original(sec):
    assert _classify(sec, "revenue", 70.0, "2009-09-26", "2009-10-27").cls == sec.NO_ORIG


def test_capex_compares_magnitudes(sec):
    assert _classify(sec, "capex", -12.0, "2019-09-28", "2019-11-01").cls == sec.OK


def test_verdict_rule(sec):
    def overall(n, look, other=0):
        return sec.rates({sec.OK: n - look - other, sec.LOOKAHEAD: look, sec.OTHER: other})

    assert sec.verdict(overall(500, 0), {})["status"] == "INCONCLUSIVE"
    assert sec.verdict(overall(5000, 10), {"revenue": overall(500, 5)})["status"] == "LOOKAHEAD_IMMATERIAL"
    material = sec.verdict(overall(5000, 10), {"revenue": overall(500, 20)})
    assert material["status"] == "LOOKAHEAD_MATERIAL" and material["items_over_limit"] == ["revenue"]
    assert any("Keep backtest_eligible = false" in m for m in material["backtest_eligible_meaning"])
    assert sec.verdict(overall(5000, 100), {})["status"] == "LOOKAHEAD_MATERIAL"


# ── sampling and CIK maps ────────────────────────────────────────────────────
def test_sample_is_stratified_reproducible_and_keeps_the_anchor(sec):
    files = {}
    profiles = {}
    for i in range(40):
        sym = f"S{i:02d}"
        files[f"market=US/statement=income/freq=annual/symbol={sym}/part-0.parquet"] = {"rows": [5, 20, 35][i % 3]}
        profiles[sym] = {"sector": ["Energy", "Technology", "Utilities", "Healthcare"][i % 4], "cik": str(1000 + i),
                         "country": "US", "is_etf": False, "is_fund": False}
    files["market=US/statement=income/freq=annual/symbol=AAPL/part-0.parquet"] = {"rows": 42}
    profiles["AAPL"] = {"sector": "Technology", "cik": "0000320193", "country": "US"}
    files["market=US/statement=income/freq=annual/symbol=FRGN/part-0.parquet"] = {"rows": 20}
    profiles["FRGN"] = {"sector": "Energy", "cik": "999", "country": "GB"}
    income = sec.Build("income", Path("x"), "b", "income_statement", {}, files)
    picks, problems = sec.choose_sample(income, profiles, {}, n=12)
    again, _ = sec.choose_sample(income, profiles, {}, n=12)
    assert picks == again and len(picks) == 12 and picks[0].symbol == "AAPL" and not problems
    assert {p.sector for p in picks} == {"Energy", "Technology", "Utilities", "Healthcare"}
    assert len({p.history for p in picks}) == 3
    assert "FRGN" not in {p.symbol for p in picks}
    assert sec.choose_sample(income, profiles, {}, n=12, seed="other")[0] != picks


def test_cik_map_formats(sec, tmp_path):
    js = tmp_path / "company_tickers.json"
    js.write_text(json.dumps({"0": {"cik_str": 320193, "ticker": "AAPL", "title": "Apple Inc."}}))
    gz = tmp_path / "t.json.gz"
    gz.write_bytes(gzip.compress(js.read_bytes()))
    csv = tmp_path / "map.csv"
    csv.write_text("# symbol,cik\nmsft,789019\n")
    assert sec.load_cik_map(js) == {"AAPL": 320193} == sec.load_cik_map(gz)
    assert sec.load_cik_map(csv) == {"MSFT": 789019}


# ── refusals: no network without --fetch and SEC_USER_AGENT ──────────────────
def test_refuses_without_fetch_when_nothing_is_cached(sec, tmp_path, capsys):
    opener = FakeSec()
    lake = make_lake(tmp_path, sec)
    assert sec.main(run_args(tmp_path, lake), opener=opener) == 1
    err = capsys.readouterr().err
    assert "REFUSED" in err and "--fetch" in err and "SEC_USER_AGENT" in err
    assert opener.calls == [] and not (tmp_path / "cache").exists() and not (tmp_path / "out").exists()


def test_refuses_fetch_without_user_agent(sec, tmp_path, capsys):
    opener = FakeSec()
    lake = make_lake(tmp_path, sec)
    assert sec.main(run_args(tmp_path, lake, "--fetch"), opener=opener) == 1
    err = capsys.readouterr().err
    assert "SEC_USER_AGENT is not set" in err and "Nothing was sent" in err
    assert opener.calls == [] and not (tmp_path / "cache").exists()


def test_refuses_a_user_agent_without_a_contact_and_never_shows_it(sec, tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("SEC_USER_AGENT", "Example Org research team")
    opener = FakeSec()
    lake = make_lake(tmp_path, sec)
    assert sec.main(run_args(tmp_path, lake, "--fetch"), opener=opener) == 1
    out = capsys.readouterr()
    assert "does not look like" in out.err and "Example Org research team" not in out.out + out.err
    assert opener.calls == []


# ── a full run on fixtures, then a cache-only rerun ──────────────────────────
def test_fetch_then_report_and_resume_without_network(sec, tmp_path, capsys, caplog):
    caplog.set_level(logging.DEBUG)
    (tmp_path / "fake.env").write_text(f'export SEC_USER_AGENT="{UA}"\n')  # the fake .env, not the environment
    lake = make_lake(tmp_path, sec)
    opener, clock = FakeSec(), FakeClock()
    assert sec.main(run_args(tmp_path, lake, "--fetch"), opener=opener, sleep=clock.sleep, clock=clock) == 0
    assert [u.rsplit("/", 1)[1] for u, _ in opener.calls] == [f"CIK{CIK:010d}.json", f"CIK{CIK_404:010d}.json"]
    assert all(h["User-Agent"] == UA for _, h in opener.calls)  # sent to SEC, and only there
    assert clock.sleeps and all(s <= sec.MIN_INTERVAL_S for s in clock.sleeps)
    assert clock.sleeps == [pytest.approx(sec.MIN_INTERVAL_S)]  # the second request waited its turn

    report = json.loads((tmp_path / "out" / f"{sec.REPORT_STEM}.json").read_text())
    assert report["classes"] == {sec.OK: 5, sec.LOOKAHEAD: 3, sec.DATED: 0, sec.SPLIT: 1, sec.OTHER: 1,
                                 sec.NO_SEC: 2, sec.NO_ORIG: 1, sec.NO_FMP: 21}
    assert report["skipped_pre_xbrl"] == 1 and report["companies_without_facts"] == ["EXTW"]
    assert report["filed"]["by_item"]["revenue"]["counts"] == {sec.OK: 3, sec.LOOKAHEAD: 2, sec.NO_ORIG: 1}
    assert report["filed"]["overall"]["lookahead_rate"] == pytest.approx(3 / 10)
    assert set(report["filed"]["by_era"]) == {"2008-2010", "2017-2019", "2020-2022"}
    assert report["filed"]["by_filing_year"]["2020"]["counts"][sec.LOOKAHEAD] == 2
    assert report["lookahead_days_early"] == {"n": 3, "median": 364, "max": 364}
    assert report["filing_date_vs_sec_original"] == {"same_day": 7}
    assert report["verdict"]["status"] == "INCONCLUSIVE"
    md = (tmp_path / "out" / f"{sec.REPORT_STEM}.md").read_text()
    assert "LOOKAHEAD_RISK" in md and "backtest_eligible" in md and "| revenue |" in md

    ingest = next((tmp_path / "cache").glob("ingest=*"))
    manifest = sec.read_manifest(ingest)
    assert manifest[CIK]["status"] == 200 and manifest[CIK_404]["status"] == 404
    assert sec.facts_path(ingest, CIK).is_file() and not sec.facts_path(ingest, CIK_404).exists()

    # rerun from the cache: no --fetch, no User-Agent needed, no request
    (tmp_path / "fake.env").write_text("OTHER_VAR=1\n")
    opener2 = FakeSec()
    assert sec.main(run_args(tmp_path, lake, "--resume"), opener=opener2) == 0
    assert opener2.calls == []
    assert json.loads((tmp_path / "out" / f"{sec.REPORT_STEM}.json").read_text())["classes"] == report["classes"]

    # resuming a fetch requests nothing already cached or answered 404
    (tmp_path / "fake.env").write_text(f"SEC_USER_AGENT={UA}\n")
    opener3 = FakeSec()
    assert sec.main(run_args(tmp_path, lake, "--fetch", "--resume"), opener=opener3, sleep=clock.sleep, clock=clock) == 0
    assert opener3.calls == []

    printed = capsys.readouterr()
    for text in (printed.out, printed.err, caplog.text, _all_text(tmp_path / "cache"), _all_text(tmp_path / "out")):
        assert UA not in text and "research@example.invalid" not in text


def test_throttle_stops_and_rerun_resumes(sec, tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("SEC_USER_AGENT", UA)
    lake = make_lake(tmp_path, sec)
    url = sec.FACTS_URL.format(cik=CIK)
    clock = FakeClock()
    assert sec.main(run_args(tmp_path, lake, "--fetch"), opener=FakeSec({url: 429}), sleep=clock.sleep, clock=clock) == 2
    err = capsys.readouterr().err
    assert "HTTP 429" in err and "--resume" in err and UA not in err
    opener = FakeSec()
    assert sec.main(run_args(tmp_path, lake, "--fetch", "--resume"), opener=opener, sleep=clock.sleep, clock=clock) == 0
    assert [u for u, _ in opener.calls] == [url, sec.FACTS_URL.format(cik=CIK_404)]


def test_network_errors_and_repr_never_show_the_user_agent(sec):
    def boom(url, headers):
        raise OSError(f"connection reset while sending {headers['User-Agent']}")

    client = sec.SecClient(UA, opener=boom, sleep=lambda s: None, clock=lambda: 0.0)
    assert UA not in repr(client)
    with pytest.raises(sec.FetchStopped) as exc:
        client.get(sec.FACTS_URL.format(cik=CIK))
    assert UA not in str(exc.value) and "<REDACTED>" in str(exc.value)
    capped = sec.SecClient(UA, opener=FakeSec(), sleep=lambda s: None, clock=lambda: 0.0, max_requests=1)
    capped.get(sec.FACTS_URL.format(cik=CIK))
    with pytest.raises(sec.FetchStopped, match="request cap"):
        capped.get(sec.FACTS_URL.format(cik=CIK))


def test_a_lake_file_that_does_not_match_its_build_is_refused(sec, tmp_path, capsys):
    lake = make_lake(tmp_path, sec)
    rel = sec.file_rel("income", "annual", "EXCO")
    (lake["income"] / rel).write_bytes((lake["income"] / rel).read_bytes() + b"x")
    build = sec.open_build("income", lake["income"])
    with pytest.raises(sec.CheckError, match="does not match"):
        sec.read_rows(build, rel)
