"""Tests for validate, the dataset registry gate, promote and snapshot (ADR-046, story E09-S5).

Acceptance (docs/fmp/14-implementation-roadmap.md §4):
    * promotion without approval exits non-zero and writes nothing
    * existing snapshots verify unchanged after a promote
Required tests: refusal path · idempotent promote · snapshot verification.

Also: every way an ingest can be damaged or incomplete fails the gate; a report is
deterministic; an approval covers exactly one report; a build directory is never
touched once it exists. Offline — scripted transport, temp directories. Nothing here
contacts FMP, reads a real key, or touches the real lake or registry.

Run:  python -m pytest tests/backtest/test_provider_promote.py -q
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
import gzip
import hashlib
import json
from pathlib import Path
import sys

import pytest

_REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_REPO / "services"))
sys.path.insert(0, str(_REPO / "scripts" / "backtest"))

from backtesting.providers import fmp  # noqa: E402
from backtesting.providers.base import ProviderConfigError  # noqa: E402
from backtesting.providers.catalog import CatalogError, load_catalog  # noqa: E402
from backtesting.providers.promote import (  # noqa: E402
    BUILD_META,
    Column,
    Curator,
    build_id_for,
    verify_build,
)
from backtesting.providers.registry import (  # noqa: E402
    PromotionRefused,
    RegistryError,
    load_registry,
)
from backtesting.providers.transport import RawResponse  # noqa: E402
from backtesting.providers.validate import REPORT_JSON, REPORT_MD  # noqa: E402
import fmp_ingest  # noqa: E402

KEY = "PROMOTE-TEST-KEY-0123456789"
DAY = date(2026, 12, 21)
SYMBOLS = ["AAPL", "MSFT", "JPM", "IBM"]
BARS = [date(1990, 1, 1) + timedelta(days=i) for i in range(12_000)]  # ends 2022-11-08


def _profile(symbol: str) -> dict:
    return {"symbol": symbol, "isin": f"US{symbol}", "exchange": "NASDAQ", "currency": "USD", "country": "US",
            "ipoDate": "1990-01-02", "isEtf": False, "isActivelyTrading": True, "sector": "Technology"}


def _bar(symbol: str, day: date) -> dict:
    return {"symbol": symbol, "date": day.isoformat(), "open": 10.0, "high": 11.0, "low": 9.5, "close": 10.5,
            "volume": 1000}


class FakeFmp:
    """A scripted FMP. ``override[(path, symbol)]`` replaces the rows for one request."""

    def __init__(self):
        self.calls = 0
        self.override: dict[tuple[str, str], list] = {}
        self.fail: dict[str, list[RawResponse]] = {}
        self.auth = "header"

    def get(self, path, params, cap):
        self.calls += 1
        symbol = params.get("symbol", "")
        if self.fail.get(symbol):
            return self.fail[symbol].pop(0)
        if (path, symbol) in self.override:
            rows = self.override[(path, symbol)]
        elif path == "profile":
            rows = [_profile(symbol)]
        elif path == "splits":
            rows = [] if symbol == "SPY" else [{"symbol": symbol, "date": "2020-08-31", "numerator": 4, "denominator": 1}]
        elif path == "historical-price-eod/full":
            lo, hi = date.fromisoformat(params["from"]), date.fromisoformat(params["to"])
            rows = [_bar(symbol, d) for d in sorted((d for d in BARS if lo <= d <= hi), reverse=True)[:5000]]
        elif path == "profile-bulk":  # CSV in parts; the list ends with HTTP 400, as FMP's does
            if params["part"] >= 2:
                return RawResponse(400, {}, b"Query Error: Invalid or missing query parameter - part", 54, False, 0.0)
            text = "symbol,isin,sector\n" + "".join(f"P{params['part']}{i},IN{i},Tech\n" for i in range(3))
            return RawResponse(200, {}, text.encode(), len(text), False, 0.0)
        elif path == "dividends-calendar":
            rows = [{"symbol": f"S{i}", "date": "2026-12-01"} for i in range(4000)]
        else:
            rows = []
        raw = json.dumps(rows).encode()
        return RawResponse(200, {}, raw[:cap], len(raw) // 5, len(raw) > cap, 0.0)


def _profile_rows(responses):
    rows = []
    for resp in responses:
        for rec in resp.records:
            rows.append({"symbol": rec["symbol"], "isin": rec.get("isin"),
                         "ipo_date": date.fromisoformat(rec["ipoDate"]), "is_etf": rec["isEtf"],
                         "raw_ref": resp.raw_ref, "retrieved_at": resp.retrieved_at})
    return {"part-0.parquet": rows}


PROFILE_COLUMNS = (Column("symbol", "string", nullable=False), Column("isin", "string"),
                   Column("ipo_date", "date"), Column("is_etf", "bool"))
PROFILE = Curator("profile", "lake", "reference/test_profile", 1, "t1", PROFILE_COLUMNS, _profile_rows)


class Env:
    def __init__(self, tmp_path: Path):
        self.tmp = tmp_path
        self.data = tmp_path / "data"
        self.registry = tmp_path / "governance" / "fmp-datasets.toml"
        self.transport = FakeFmp()
        self.curators: dict[str, Curator] = {"profile": PROFILE}

    def adapter(self, **kw) -> fmp.FmpAdapter:
        base = {"landing_root": self.data / "quarantine" / "fmp", "data_root": self.data,
                "registry_path": self.registry, "ledger_path": self.tmp / "governance" / "usage.jsonl",
                "transport": self.transport, "secret_for_redaction": KEY, "pace_s": 0.0, "sleep": lambda _s: None,
                "curators": self.curators}
        return fmp.FmpAdapter(**(base | kw))

    def fetch(self, dataset: str, sets: dict, **scope) -> Path:
        adapter = self.adapter()
        ingest_dir = adapter.ingest_dir(dataset, DAY)
        adapter.fetch(adapter.plan(dataset, {"sets": sets, **scope}), ingest_dir)
        return ingest_dir

    def validated(self, dataset: str = "profile", sets: dict | None = None) -> tuple[Path, dict]:
        ingest_dir = self.fetch(dataset, sets or {"symbol": SYMBOLS})
        return ingest_dir, self.adapter().validate(dataset, ingest_dir)

    def approve(self, report: dict, *, dataset: str = "profile", state: str = "PROMOTED", **over) -> None:
        fields = {"trust_state": state, "backtest_eligible": state == "PROMOTED",
                  "eligibility_note": "" if state == "PROMOTED" else "research only",
                  "gate_report": f"{report['ingest']}/{REPORT_JSON}", "gate_report_sha256": report["report_sha256"],
                  "approved_by": "Test Operator", "approved_on": date(2026, 12, 22)} | over
        self.write_registry({dataset: fields})

    def write_registry(self, datasets: dict[str, dict], *, head: str = 'schema_version = 1\nprovider = "fmp"\n') -> None:
        lines = [head]
        for name, fields in datasets.items():
            lines.append(f"[datasets.{name}]")
            for key, value in fields.items():
                if isinstance(value, bool):
                    lines.append(f"{key} = {'true' if value else 'false'}")
                elif isinstance(value, date):
                    lines.append(f"{key} = {value.isoformat()}")
                else:
                    lines.append(f"{key} = {json.dumps(value)}")
        self.registry.parent.mkdir(parents=True, exist_ok=True)
        self.registry.write_text("\n".join(lines) + "\n")


@pytest.fixture
def env(tmp_path) -> Env:
    return Env(tmp_path)


def _tree(root: Path) -> dict[str, str]:
    """Every file under ``root`` with its content hash (and every directory, as a marker)."""
    if not root.exists():
        return {}
    out = {}
    for p in sorted(root.rglob("*")):
        rel = str(p.relative_to(root))
        out[rel] = hashlib.sha256(p.read_bytes()).hexdigest() if p.is_file() else "<dir>"
    return out


def _findings(report: dict, severity: str = "ERROR") -> dict[str, dict]:
    return {f["check"]: f for f in report["findings"] if f["severity"] == severity}


def _manifest(ingest_dir: Path) -> list[dict]:
    return [json.loads(line) for line in (ingest_dir / "_manifest.jsonl").read_text().splitlines()]


# ── validate: a clean ingest ─────────────────────────────────────────────────
def test_clean_ingest_passes_and_writes_a_deterministic_report(env):
    ingest_dir, report = env.validated()
    assert (report["verdict"], report["errors"], report["warnings"]) == ("PASS", 0, 0)
    assert report["ingest"] == "quarantine/fmp/dataset=profile/ingest_date=2026-12-21"
    counts = report["counts"]
    assert (counts["responses"], counts["rows"], counts["scope_items_complete"], counts["scope_items_incomplete"]) == (4, 4, 4, 0)
    stored = (ingest_dir / REPORT_JSON).read_bytes()
    assert hashlib.sha256(stored).hexdigest() == report["report_sha256"]
    markdown = (ingest_dir / REPORT_MD).read_text()
    assert "**Verdict: PASS**" in markdown and report["report_sha256"] in markdown
    assert "A PASS promotes nothing" in markdown
    # undeclared fields are recorded, never fatal
    assert report["fields"]["sector"] == {"present": 4, "non_null": 4, "declared": False}
    assert report["fields"]["isin"]["declared"] is True
    assert "sector" in _findings(report, "INFO")["fields"]["examples"]
    # validating an unchanged ingest again reproduces the same bytes
    again = env.adapter().validate("profile", ingest_dir)
    assert again["report_sha256"] == report["report_sha256"]
    assert (ingest_dir / REPORT_JSON).read_bytes() == stored and (ingest_dir / REPORT_MD).read_text() == markdown


def test_validate_needs_no_key_and_no_network_and_changes_no_raw_file(env, monkeypatch):
    ingest_dir = env.fetch("profile", {"symbol": SYMBOLS})
    raw_before = _tree(ingest_dir)
    calls = env.transport.calls
    monkeypatch.delenv(fmp.KEY_NAME, raising=False)
    offline = fmp.FmpAdapter(landing_root=env.data / "quarantine" / "fmp", ledger_path=env.tmp / "l.jsonl",
                             env_path=env.tmp / "absent.env")  # no transport, no key anywhere
    assert offline.validate("profile", ingest_dir)["verdict"] == "PASS"
    assert env.transport.calls == calls
    after = _tree(ingest_dir)
    assert {k: v for k, v in after.items() if not k.startswith("_gate_report")} == raw_before
    assert KEY not in (ingest_dir / REPORT_JSON).read_text() + (ingest_dir / REPORT_MD).read_text()


def test_date_windowed_series_is_complete_across_three_windows(env):
    _, report = env.validated("eod_full", {"symbol": ["AAPL"]})
    assert report["verdict"] == "PASS", report["findings"]
    assert (report["counts"]["responses"], report["counts"]["rows"], report["counts"]["scope_items"]) == (3, 12_000, 1)
    assert report["date_range"] == {"field": "date", "oldest": "1990-01-01", "newest": "2022-11-08"}
    assert "ohlc_sanity" in report["checks_run"]


# ── validate: schema ─────────────────────────────────────────────────────────
def test_missing_required_field_fails_and_raw_is_kept(env):
    env.transport.override[("profile", "MSFT")] = [{k: v for k, v in _profile("MSFT").items() if k != "isin"}]
    ingest_dir, report = env.validated()
    assert report["verdict"] == "FAIL"
    assert _findings(report)["required_fields"]["examples"] == ["isin: 1 row(s)"]
    assert len(list((ingest_dir / "responses").glob("*.gz"))) == 4  # schema drift: nothing promoted, raw kept


def test_empty_required_field_is_a_warning_not_a_failure(env):
    env.transport.override[("profile", "MSFT")] = [_profile("MSFT") | {"isin": ""}]
    _, report = env.validated()
    assert report["verdict"] == "PASS" and report["warnings"] == 1
    assert _findings(report, "WARN")["required_fields"]["count"] == 1


def test_value_that_does_not_parse_as_its_declared_type_fails(env):
    env.transport.override[("profile", "IBM")] = [_profile("IBM") | {"ipoDate": "13/01/1978", "isEtf": "maybe"}]
    _, report = env.validated()
    finding = _findings(report)["field_types"]
    assert report["verdict"] == "FAIL" and finding["count"] == 2
    assert any("ipoDate (date)" in e for e in finding["examples"])


def test_wrong_symbol_in_the_response_fails(env):
    env.transport.override[("profile", "JPM")] = [_profile("XXXX")]
    _, report = env.validated()
    assert _findings(report)["symbol_matches_request"]["examples"] == ["asked JPM, got XXXX"]


def test_catalog_rejects_an_unknown_field_type(tmp_path):
    path = tmp_path / "c.toml"
    path.write_text('schema_version = 1\n[datasets.x]\npath = "x"\nmarkets = ["US"]\nfield_types = { a = "money" }\n')
    with pytest.raises(CatalogError, match="field_types"):
        load_catalog(path)


# ── validate: integrity ──────────────────────────────────────────────────────
def test_corrupt_missing_and_stray_response_files_fail(env):
    ingest_dir = env.fetch("profile", {"symbol": SYMBOLS})
    files = sorted((ingest_dir / "responses").glob("*.gz"))
    files[0].write_bytes(gzip.compress(b'[{"symbol": "EVIL"}]'))  # content no longer matches the manifest hash
    files[1].unlink()
    (ingest_dir / "responses" / ("f" * 64 + ".json.gz")).write_bytes(gzip.compress(b"[]"))
    report = env.adapter().validate("profile", ingest_dir)
    assert report["verdict"] == "FAIL"
    messages = sorted(f["message"] for f in report["findings"] if f["check"] == "integrity")
    assert messages == ["file in responses/ with no manifest line",
                        "response file is corrupt or does not match its manifest hash",
                        "response file named in the manifest is not on disk"]
    assert report["counts"]["scope_items_incomplete"] == 2  # both damaged symbols are incomplete too


def test_manifest_line_whose_hash_does_not_match_its_parameters_fails(env):
    ingest_dir = env.fetch("profile", {"symbol": SYMBOLS})
    lines = _manifest(ingest_dir)
    lines[0]["params"] = {"symbol": "TSLA"}  # the file was fetched for another symbol
    (ingest_dir / "_manifest.jsonl").write_text("".join(json.dumps(r, sort_keys=True) + "\n" for r in lines))
    report = env.adapter().validate("profile", ingest_dir)
    assert report["verdict"] == "FAIL"
    assert any("request hash does not match" in f["message"] for f in report["findings"])


def test_torn_manifest_line_is_tolerated_with_a_warning(env):
    ingest_dir = env.fetch("profile", {"symbol": SYMBOLS})
    with open(ingest_dir / "_manifest.jsonl", "a") as fh:
        fh.write('{"torn": ')  # a run died mid-write
    report = env.adapter().validate("profile", ingest_dir)
    assert report["verdict"] == "PASS" and _findings(report, "WARN")["manifest"]["count"] == 1


# ── validate: completeness ───────────────────────────────────────────────────
def test_response_at_the_row_cap_is_incomplete(env):
    _, report = env.validated("dividends_calendar", {"from": ["2026-12-01"], "to": ["2026-12-31"]})
    assert report["verdict"] == "FAIL"
    assert "at_row_cap_4000_no_further_page" in _findings(report)["completeness"]["examples"][0]
    assert "last_run" in _findings(report)  # the fetch run said so too


def test_request_that_failed_and_was_never_fetched_again_is_incomplete(env):
    env.transport.fail["IBM"] = [RawResponse(500, {}, b"oops", 4, False, 0.0)] * 3
    ingest_dir, report = env.validated()
    assert report["verdict"] == "FAIL" and report["counts"]["responses"] == 3
    example = _findings(report)["completeness"]["examples"][0]
    assert '"symbol": "IBM"' in example and "response_not_on_disk" in example
    # resuming fills the gap, and the same ingest then passes
    env.fetch("profile", {"symbol": SYMBOLS})
    assert env.adapter().validate("profile", ingest_dir)["verdict"] == "PASS"


def test_missing_window_of_a_paged_series_is_incomplete(env):
    ingest_dir = env.fetch("eod_full", {"symbol": ["AAPL"]})
    middle = sorted(_manifest(ingest_dir), key=lambda r: r["params"]["to"])[1]
    (ingest_dir / middle["body_file"]).unlink()
    report = env.adapter().validate("eod_full", ingest_dir)
    assert report["verdict"] == "FAIL" and report["counts"]["scope_items_incomplete"] == 1


def test_fetch_run_that_stopped_early_fails_even_if_what_landed_is_fine(env):
    ingest_dir = env.fetch("profile", {"symbol": SYMBOLS}, max_calls=2)
    report = env.adapter().validate("profile", ingest_dir)
    assert report["counts"]["scope_items_incomplete"] == 0  # the two that landed are complete
    assert report["verdict"] == "FAIL" and "never requested" in " ".join(_findings(report)["last_run"]["examples"])


def test_empty_scope_item_is_no_data_not_coverage(env):
    _, report = env.validated("splits", {"symbol": ["AAPL", "SPY"]})
    assert report["verdict"] == "PASS" and report["counts"]["scope_items_empty"] == 1
    assert "never as coverage" in _findings(report, "WARN")["no_data"]["message"]
    _, empty = Env(env.tmp / "second").validated("splits", {"symbol": ["SPY"]})  # an ingest with nothing in it
    assert empty["verdict"] == "FAIL" and "no rows at all" in _findings(empty)["no_data"]["message"]


def test_list_that_ends_with_its_declared_status_validates_as_complete(env):
    ingest_dir = env.fetch("profile_bulk", {})  # no scope keys: one list, fetched in parts
    report = env.adapter().validate("profile_bulk", ingest_dir)
    assert report["verdict"] == "PASS", report["findings"]
    assert (report["counts"]["responses"], report["counts"]["rows"], report["counts"]["scope_items_complete"]) == (2, 6, 1)
    refused = [r for r in _manifest(ingest_dir) if r["status"] == 400]
    assert len(refused) == 1 and refused[0]["error_excerpt"].startswith("Query Error") and refused[0]["body_file"] is None
    # if a part goes missing, the declared end no longer makes the fetch complete
    victim = next(r for r in _manifest(ingest_dir) if r["params"] == {"part": 1})
    (ingest_dir / victim["body_file"]).unlink()
    assert env.adapter().validate("profile_bulk", ingest_dir)["verdict"] == "FAIL"


# ── validate: dataset checks ─────────────────────────────────────────────────
def test_impossible_bars_duplicate_dates_and_bad_split_ratios_fail(env):
    day = date(2022, 11, 8)
    env.transport.override[("historical-price-eod/full", "AAPL")] = [
        _bar("AAPL", day),
        _bar("AAPL", day),  # the same date twice
        _bar("AAPL", day - timedelta(days=1)) | {"high": 9.0},  # high below low
        _bar("AAPL", day - timedelta(days=2)) | {"close": 12.0},  # close above high: rounding-style, a warning
    ]
    _, bars = env.validated("eod_full", {"symbol": ["AAPL"]})
    assert bars["verdict"] == "FAIL"
    assert _findings(bars)["duplicate_dates"]["count"] == 1 and _findings(bars)["ohlc_sanity"]["count"] == 1
    assert _findings(bars, "WARN")["ohlc_sanity"]["count"] == 1
    env.transport.override[("splits", "MSFT")] = [{"symbol": "MSFT", "date": "2003-02-18", "numerator": 2, "denominator": 0}]
    _, splits = env.validated("splits", {"symbol": ["MSFT"]})
    assert _findings(splits)["split_ratio"]["examples"] == ["MSFT 2003-02-18: 2.0:0.0"]


# ── registry ─────────────────────────────────────────────────────────────────
def test_real_registry_and_curators_are_consistent_with_the_catalog():
    catalog = fmp.load_fmp_catalog()
    entries = load_registry(fmp.REGISTRY_PATH, known_datasets=set(catalog))
    assert "profile" in entries
    assert set(fmp.CURATORS) <= set(catalog)
    for name, curator in fmp.CURATORS.items():
        curator.check()
        assert curator.dataset == name
    real = fmp.FmpAdapter()
    assert (real.data_root, real.registry_path) == (fmp.DATA_ROOT, fmp.REGISTRY_PATH)


SHA = "a" * 64
GOOD = {"trust_state": "PROMOTED", "backtest_eligible": True, "gate_report": "quarantine/fmp/x/_gate_report.json",
        "gate_report_sha256": SHA, "approved_by": "Test Operator", "approved_on": date(2026, 12, 22)}


@pytest.mark.parametrize(("fields", "match"), [
    (GOOD | {"surprise": "x"}, "unknown keys"),
    (GOOD | {"trust_state": "APPROVED"}, "trust_state must be one of"),
    (GOOD | {"approved_by": ""}, "approved_by"),
    (GOOD | {"approved_by": "Claude"}, "approved_by"),
    (GOOD | {"approved_by": "TBD"}, "approved_by"),
    ({k: v for k, v in GOOD.items() if k != "approved_on"}, "approved_on"),
    (GOOD | {"approved_on": "2026-12-22"}, "TOML date"),
    (GOOD | {"gate_report_sha256": "abc"}, "gate_report_sha256"),
    (GOOD | {"gate_report": ""}, "gate_report"),
    (GOOD | {"trust_state": "RESEARCH_ONLY"}, "backtest_eligible = true needs trust_state PROMOTED"),
    (GOOD | {"trust_state": "QUARANTINED"}, "backtest_eligible = true needs trust_state PROMOTED"),
    (GOOD | {"trust_state": "RESEARCH_ONLY", "backtest_eligible": False}, "eligibility_note"),
    (GOOD | {"backtest_eligible": "yes"}, "true or false"),
])
def test_registry_rejects_malformed_or_unsigned_entries(env, fields, match):
    env.write_registry({"profile": fields})
    with pytest.raises(RegistryError, match=match):
        load_registry(env.registry, known_datasets={"profile"})


def test_registry_rejects_unknown_datasets_versions_and_a_missing_file(env):
    with pytest.raises(RegistryError, match="no dataset registry"):
        load_registry(env.registry)
    env.write_registry({"not_in_catalog": {"trust_state": "QUARANTINED"}})
    with pytest.raises(RegistryError, match="not datasets in the catalog"):
        load_registry(env.registry, known_datasets={"profile"})
    env.write_registry({}, head="schema_version = 2\n")
    with pytest.raises(RegistryError, match="schema_version"):
        load_registry(env.registry)
    env.write_registry({"profile": {"trust_state": "QUARANTINED"}})
    entry = load_registry(env.registry, known_datasets={"profile"})["profile"]
    assert (entry.promotable, entry.backtest_eligible, entry.approved_by) == (False, False, "")


# ── promote: refusals write nothing ──────────────────────────────────────────
def _assert_refused(env: Env, ingest_dir: Path, match: str, *, error=PromotionRefused) -> None:
    lake_before, raw_before = _tree(env.data / "lake"), _tree(ingest_dir)
    with pytest.raises(error, match=match):
        env.adapter().promote("profile", ingest_dir)
    assert _tree(env.data / "lake") == lake_before and _tree(ingest_dir) == raw_before


def test_promote_without_a_registry_or_an_entry_is_refused(env):
    ingest_dir, _ = env.validated()
    _assert_refused(env, ingest_dir, "no dataset registry", error=RegistryError)
    env.write_registry({"splits": {"trust_state": "QUARANTINED"}})
    _assert_refused(env, ingest_dir, "has no registry entry")
    assert not (env.data / "lake").exists()


@pytest.mark.parametrize("state", ["QUARANTINED", "VALIDATED", "REJECTED"])
def test_promote_of_an_unapproved_dataset_exits_non_zero_and_writes_nothing(env, state, capsys):
    ingest_dir, _ = env.validated()
    env.write_registry({"profile": {"trust_state": state}})
    _assert_refused(env, ingest_dir, f"is {state} in the registry")
    before = _tree(env.data)
    code = fmp_ingest.main(["promote", "--dataset", "profile"], adapter_factory=env.adapter)
    assert code == 1 and "REFUSED" in capsys.readouterr().out
    assert _tree(env.data) == before and not (env.data / "lake").exists()


def test_approval_covers_exactly_one_report(env):
    ingest_dir, report = env.validated()
    env.approve(report, gate_report_sha256="b" * 64)
    _assert_refused(env, ingest_dir, "not the one that was approved")
    env.approve(report, gate_report="quarantine/fmp/dataset=profile/ingest_date=2026-11-30/_gate_report.json")
    _assert_refused(env, ingest_dir, "Each ingest needs its own approval")
    (ingest_dir / REPORT_JSON).unlink()
    env.approve(report)
    _assert_refused(env, ingest_dir, "run validate first")


def test_a_failing_report_cannot_be_promoted_even_if_someone_approves_it(env):
    env.transport.override[("profile", "MSFT")] = [{"symbol": "MSFT"}]
    ingest_dir, report = env.validated()
    assert report["verdict"] == "FAIL"
    env.approve(report)
    _assert_refused(env, ingest_dir, "only a PASS can be promoted")


def test_ingest_changed_after_validation_is_refused(env):
    ingest_dir, report = env.validated()
    env.approve(report)
    env.fetch("profile", {"symbol": [*SYMBOLS, "KO"]})  # a later run adds a response
    _assert_refused(env, ingest_dir, "changed after it was validated")


def test_response_file_damaged_after_validation_is_refused(env):
    ingest_dir, report = env.validated()
    env.approve(report)
    victim = sorted((ingest_dir / "responses").glob("*.gz"))[0]
    victim.write_bytes(gzip.compress(json.dumps([_profile("EVIL")]).encode()))
    _assert_refused(env, ingest_dir, "the ingest is damaged")
    assert not any((env.data / "lake").rglob("*")) if (env.data / "lake").exists() else True


def test_approved_dataset_without_a_curator_is_refused(env):
    ingest_dir, report = env.validated()
    env.approve(report)
    env.curators.clear()
    _assert_refused(env, ingest_dir, "no curator is registered")


def _bad_curator(**change) -> Curator:
    fields = {"dataset": "profile", "lake": "lake", "table": "reference/test_profile", "schema_version": 1,
              "version": "t1", "columns": PROFILE_COLUMNS, "curate": _profile_rows}
    return Curator(**(fields | change))


@pytest.mark.parametrize(("curate", "match"), [
    (lambda rs: {"part-0.parquet": [r | {"surprise": 1} for r in _profile_rows(rs)["part-0.parquet"]]}, "not in the declared schema"),
    (lambda rs: {"part-0.parquet": [r | {"symbol": None} for r in _profile_rows(rs)["part-0.parquet"]]}, "symbol is required"),
    (lambda rs: {"part-0.parquet": [r | {"is_etf": "no"} for r in _profile_rows(rs)["part-0.parquet"]]}, "is not a bool"),
    (lambda rs: {"part-0.parquet": [r | {"raw_ref": "quarantine/fmp/elsewhere#00"} for r in _profile_rows(rs)["part-0.parquet"]]}, "raw_ref"),
    (lambda rs: {"part-0.parquet": [r | {"provider": "nse"} for r in _profile_rows(rs)["part-0.parquet"]]}, "set by promote"),
    (lambda rs: {"../escape.parquet": _profile_rows(rs)["part-0.parquet"]}, "unusable file path"),
    (lambda rs: {"_build.parquet": _profile_rows(rs)["part-0.parquet"]}, "unusable file path"),
    (lambda rs: {"part-0.parquet": []}, "produced no rows"),
])
def test_rows_that_do_not_fit_the_declared_schema_are_refused_before_any_write(env, curate, match):
    pytest.importorskip("pyarrow")
    ingest_dir, report = env.validated()
    env.approve(report)
    env.curators["profile"] = _bad_curator(curate=curate)
    _assert_refused(env, ingest_dir, match)
    assert not (env.data / "lake").exists()


def test_redirected_adapter_never_falls_back_to_the_real_lake_or_registry(env):
    ingest_dir, _ = env.validated()
    stray = fmp.FmpAdapter(landing_root=env.data / "quarantine" / "fmp", ledger_path=env.tmp / "l.jsonl")
    assert stray.data_root is None and stray.registry_path is None
    with pytest.raises(ProviderConfigError, match="data_root and registry_path"):
        stray.promote("profile", ingest_dir)


# ── promote: the build ───────────────────────────────────────────────────────
def test_approved_ingest_is_built_into_a_new_directory_with_provenance(env):
    pq = pytest.importorskip("pyarrow.parquet")
    ingest_dir, report = env.validated()
    env.approve(report)
    raw_before = _tree(ingest_dir)
    build = env.adapter().promote("profile", ingest_dir)
    build_dir = Path(build["build_dir"])
    assert build["already_existed"] is False and build["rows"] == 4
    assert build_dir == env.data / "lake" / "reference" / "test_profile" / f"build={build['build_id']}"
    assert sorted(p.name for p in build_dir.iterdir()) == [BUILD_META, "part-0.parquet"]
    assert not list(build_dir.parent.glob(".build=*"))  # no temporary directory left behind
    assert _tree(ingest_dir) == raw_before  # raw is never moved or changed
    assert verify_build(build_dir) == []

    # Hive-style discovery turns the directory name into a ``build`` column, as it does for the
    # lake's market=/symbol= partitions; the file itself holds exactly the declared columns.
    assert pq.read_table(build_dir / "part-0.parquet").column("build").unique().to_pylist() == [build["build_id"]]
    table = pq.read_table(build_dir / "part-0.parquet", partitioning=None)
    assert table.column_names == ["symbol", "isin", "ipo_date", "is_etf", "provider", "provider_dataset",
                                  "raw_ref", "retrieved_at", "schema_version"]
    assert table.schema.metadata[b"schema_version"] == b"1" and table.schema.metadata[b"build_id"] == build["build_id"].encode()
    rows = table.to_pylist()
    assert sorted(r["symbol"] for r in rows) == sorted(SYMBOLS)
    by_hash = {r["request_hash"]: r for r in _manifest(ingest_dir)}
    for row in rows:
        assert (row["provider"], row["provider_dataset"], row["schema_version"]) == ("fmp", "profile", 1)
        assert row["ipo_date"] == date(1990, 1, 2) and row["is_etf"] is False
        ref, _, request_hash = row["raw_ref"].partition("#")
        assert ref == report["ingest"]
        assert (ingest_dir / by_hash[request_hash]["body_file"]).is_file()  # every raw_ref resolves to a file
        assert by_hash[request_hash]["params"] == {"symbol": row["symbol"]}
        assert isinstance(row["retrieved_at"], datetime) and row["retrieved_at"].utcoffset() == timedelta(0)

    meta = json.loads((build_dir / BUILD_META).read_text())
    assert meta["approval"] == {"trust_state": "PROMOTED", "backtest_eligible": True, "eligibility_note": "",
                                "approved_by": "Test Operator", "approved_on": "2026-12-22"}
    assert meta["gate"]["report_sha256"] == report["report_sha256"] and meta["gate"]["verdict"] == "PASS"
    assert meta["source"] == {"ingest": report["ingest"], "content_fingerprint": report["content_fingerprint"],
                              "responses": 4}


def test_promote_is_idempotent_and_never_touches_an_existing_build(env):
    pytest.importorskip("pyarrow")
    ingest_dir, report = env.validated()
    env.approve(report)
    first = env.adapter().promote("profile", ingest_dir)
    lake_after_first = _tree(env.data / "lake")
    mtimes = {p: p.stat().st_mtime_ns for p in Path(first["build_dir"]).iterdir()}
    second = env.adapter().promote("profile", ingest_dir)
    assert second["already_existed"] is True and second["build_id"] == first["build_id"]
    assert _tree(env.data / "lake") == lake_after_first
    assert {p: p.stat().st_mtime_ns for p in Path(first["build_dir"]).iterdir()} == mtimes

    # a changed mapping is a NEW build beside the old one, which stays byte-identical
    env.curators["profile"] = _bad_curator(version="t2")
    third = env.adapter().promote("profile", ingest_dir)
    assert third["build_id"] != first["build_id"] and third["already_existed"] is False
    after = _tree(env.data / "lake")
    assert {k: v for k, v in after.items() if f"build={third['build_id']}" not in k} == lake_after_first


def test_existing_build_that_was_modified_is_reported_and_left_alone(env):
    pytest.importorskip("pyarrow")
    ingest_dir, report = env.validated()
    env.approve(report)
    build_dir = Path(env.adapter().promote("profile", ingest_dir)["build_dir"])
    (build_dir / "part-0.parquet").write_bytes(b"tampered")
    before = _tree(env.data / "lake")
    with pytest.raises(PromotionRefused, match="does not match its own record"):
        env.adapter().promote("profile", ingest_dir)
    assert _tree(env.data / "lake") == before
    with pytest.raises(PromotionRefused, match="will not be snapshotted"):
        env.adapter().snapshot("profile")


def test_directory_squatting_on_the_build_path_is_never_overwritten(env):
    pytest.importorskip("pyarrow")
    ingest_dir, report = env.validated()
    env.approve(report)
    build_id = env.adapter().promote("profile", ingest_dir)["build_id"]
    env.curators["profile"] = _bad_curator(table="reference/other_table")
    squat = env.data / "lake" / "reference" / "other_table"
    # same content + different table => a different id; plant a foreign directory at whatever it will be
    other_id = build_id_for(env.curators["profile"], provider="fmp", content_fingerprint=report["content_fingerprint"])
    assert other_id != build_id
    (squat / f"build={other_id}").mkdir(parents=True)
    (squat / f"build={other_id}" / "someone-elses.parquet").write_bytes(b"keep me")
    before = _tree(squat)
    with pytest.raises(PromotionRefused, match="left untouched"):
        env.adapter().promote("profile", ingest_dir)
    assert _tree(squat) == before


def test_research_only_dataset_builds_but_is_never_backtest_eligible(env):
    pytest.importorskip("pyarrow")
    ingest_dir, report = env.validated()
    env.approve(report, state="RESEARCH_ONLY")
    build = env.adapter().promote("profile", ingest_dir)
    assert build["approval"]["trust_state"] == "RESEARCH_ONLY" and build["approval"]["backtest_eligible"] is False
    assert env.adapter().snapshot("profile")["scope"]["backtest_eligible"] is False


def test_curate_alone_refuses_to_write_inside_a_lake_root(env):
    pytest.importorskip("pyarrow")
    ingest_dir, _ = env.validated()  # note: no approval at all
    with pytest.raises(PromotionRefused, match="only through promote"):
        env.adapter().curate("profile", ingest_dir, env.data / "lake" / "reference" / "sneaky")
    with pytest.raises(PromotionRefused, match="only through promote"):
        env.adapter().curate("profile", ingest_dir, fmp.DATA_ROOT / "lake_v2" / "sneaky")
    assert not (env.data / "lake").exists()
    files = env.adapter().curate("profile", ingest_dir, env.tmp / "scratch" / "look")
    assert [p.name for p in files] == ["part-0.parquet"] and files[0].is_file()
    with pytest.raises(PromotionRefused, match="already exists"):
        env.adapter().curate("profile", ingest_dir, env.tmp / "scratch" / "look")


# ── snapshots ────────────────────────────────────────────────────────────────
def test_existing_snapshots_verify_unchanged_after_a_promote(env):
    pytest.importorskip("pyarrow")
    snapshot = pytest.importorskip("qe.data.snapshot")
    lake = env.data / "lake"
    old_files = []
    for symbol in ("AAPL", "MSFT"):
        path = lake / "ohlcv" / "market=US" / "segment=EQ" / f"symbol={symbol}" / "interval=1d" / "year=2020" / "part-0.parquet"
        path.parent.mkdir(parents=True)
        path.write_bytes(f"existing bars for {symbol}".encode())
        old_files.append(path)
    existing = snapshot.create_snapshot(lake, old_files, {"kind": "existing"})
    manifest_path = lake / "_snapshots" / f"{existing['snapshot_id']}.json"
    manifest_bytes = manifest_path.read_bytes()
    lake_before = _tree(lake)

    ingest_dir, report = env.validated()
    env.approve(report)
    build = env.adapter().promote("profile", ingest_dir)

    assert snapshot.verify_snapshot(lake, snapshot.load_manifest(lake, existing["snapshot_id"])) == []
    assert manifest_path.read_bytes() == manifest_bytes
    after = _tree(lake)
    assert {k: v for k, v in after.items() if k in lake_before} == lake_before  # nothing existing changed
    added = sorted(set(after) - set(lake_before))
    assert all(k == "reference" or k.startswith("reference/test_profile") for k in added), added

    # snapshot the new build: a new manifest beside the old one; both verify
    pinned = env.adapter().snapshot("profile")
    assert pinned["snapshot_id"] != existing["snapshot_id"] and pinned["n_files"] == 2
    assert pinned["scope"] == {"kind": "provider_build", "provider": "fmp", "dataset": "profile",
                               "table": "reference/test_profile", "build_id": build["build_id"],
                               "schema_version": 1, "trust_state": "PROMOTED", "backtest_eligible": True,
                               "source_ingest": report["ingest"]}
    assert snapshot.verify_snapshot(lake, snapshot.load_manifest(lake, pinned["snapshot_id"])) == []
    assert snapshot.verify_snapshot(lake, snapshot.load_manifest(lake, existing["snapshot_id"])) == []
    assert manifest_path.read_bytes() == manifest_bytes
    assert env.adapter().snapshot("profile")["snapshot_id"] == pinned["snapshot_id"]  # idempotent
    assert len(list((lake / "_snapshots").glob("ds-*.json"))) == 2
    # the snapshot detects a later change to the build
    (Path(build["build_dir"]) / "part-0.parquet").write_bytes(b"tampered")
    assert snapshot.verify_snapshot(lake, snapshot.load_manifest(lake, pinned["snapshot_id"])) != []


def test_snapshot_needs_a_build_and_a_choice_when_there_are_several(env):
    pytest.importorskip("pyarrow")
    pytest.importorskip("qe.data.snapshot")
    ingest_dir, report = env.validated()
    with pytest.raises(PromotionRefused, match="promote first"):
        env.adapter().snapshot("profile")
    env.approve(report)
    first = env.adapter().promote("profile", ingest_dir)
    env.curators["profile"] = _bad_curator(version="t2")
    second = env.adapter().promote("profile", ingest_dir)
    with pytest.raises(PromotionRefused, match="say which one with --build"):
        env.adapter().snapshot("profile")
    with pytest.raises(PromotionRefused, match="no build 'nope'"):
        env.adapter().snapshot("profile", "nope")
    ids = {env.adapter().snapshot("profile", b["build_id"])["scope"]["build_id"] for b in (first, second)}
    assert ids == {first["build_id"], second["build_id"]}


# ── the operator command ─────────────────────────────────────────────────────
def test_cli_runs_the_whole_gated_path(env, capsys):
    pytest.importorskip("pyarrow")
    pytest.importorskip("qe.data.snapshot")
    env.fetch("profile", {"symbol": SYMBOLS})
    run = lambda *argv: fmp_ingest.main(list(argv), adapter_factory=env.adapter)  # noqa: E731

    assert run("validate", "--dataset", "profile") == 0  # defaults to the latest ingest
    out = capsys.readouterr().out
    assert "Verdict        PASS" in out and "A PASS promotes nothing" in out
    sha = out.split('gate_report_sha256 = "')[1].split('"')[0]

    env.write_registry({"profile": {"trust_state": "VALIDATED"}})
    assert run("promote", "--dataset", "profile") == 1  # validated is not approved
    assert "REFUSED" in capsys.readouterr().out and not (env.data / "lake").exists()

    env.write_registry({"profile": GOOD | {
        "gate_report": "quarantine/fmp/dataset=profile/ingest_date=2026-12-21/_gate_report.json",
        "gate_report_sha256": sha}})
    assert run("registry") == 0
    listing = capsys.readouterr().out
    assert "PROMOTED" in listing and "Test Operator" in listing and "(no entry)" in listing
    assert run("promote", "--dataset", "profile", "--ingest-date", "2026-12-21") == 0
    assert "written" in capsys.readouterr().out
    assert run("promote", "--dataset", "profile") == 0
    assert "already existed" in capsys.readouterr().out
    assert run("snapshot", "--dataset", "profile") == 0
    assert "Snapshot       ds-" in capsys.readouterr().out
    assert KEY not in "".join(p.read_text(errors="replace") for p in env.data.rglob("*") if p.is_file() and p.suffix != ".gz")


def test_cli_validate_fails_with_exit_2_and_refuses_bad_input(env, capsys):
    env.transport.override[("profile", "MSFT")] = [{"symbol": "MSFT"}]
    env.fetch("profile", {"symbol": SYMBOLS})
    run = lambda *argv: fmp_ingest.main(list(argv), adapter_factory=env.adapter)  # noqa: E731
    assert run("validate", "--dataset", "profile") == 2
    assert "Verdict        FAIL" in capsys.readouterr().out
    assert run("validate", "--dataset", "splits") == 1  # nothing fetched for it
    assert run("validate", "--dataset", "profile", "--ingest-date", "2026-13-99") == 1
    assert run("validate", "--dataset", "profile", "--ingest-date", "2026-01-01") == 1  # no such ingest
    assert run("promote", "--dataset", "no_such_dataset") == 1
    assert capsys.readouterr().out.count("REFUSED") == 4
