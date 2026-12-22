"""Fixes from the 2026-12-22 independent review of the FMP round.

* CRITICAL #1: a dress-rehearsal registry must not promote through ``promote`` / ``fmp_ingest.py promote``,
  and the repository's data folder is promoted into only under the repository's registry.
* MEDIUM #5: the curator's own report (what it dropped and why) is stored in ``_build.json``.
* Test gap: the streaming write path (``Curator.streaming``) checks every file and leaves nothing behind
  when it refuses part-way.
"""

from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
import sys

import pytest

_REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_REPO / "services"))
sys.path.insert(0, str(_REPO / "scripts" / "backtest"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from backtesting.providers import fmp  # noqa: E402
from backtesting.providers.promote import BUILD_META, Curator  # noqa: E402
from backtesting.providers.registry import REHEARSAL_APPROVER, PromotionRefused  # noqa: E402
import fmp_ingest  # noqa: E402
from test_provider_promote import PROFILE, PROFILE_COLUMNS, Env, _profile_rows, _tree  # noqa: E402


@pytest.fixture
def env(tmp_path) -> Env:
    return Env(tmp_path)


# ── CRITICAL #1 ───────────────────────────────────────────────────────────────
def test_a_rehearsal_approval_is_refused_by_plain_promote(env):
    ingest_dir, report = env.validated()
    env.approve(report, approved_by=REHEARSAL_APPROVER)
    before = _tree(env.data)
    with pytest.raises(PromotionRefused, match="dress-rehearsal registry"):
        env.adapter().promote("profile", ingest_dir)
    assert _tree(env.data) == before


def test_a_rehearsal_approval_is_refused_through_the_operator_command(env, capsys):
    _, report = env.validated()
    env.approve(report, approved_by=REHEARSAL_APPROVER)
    before = _tree(env.data)
    code = fmp_ingest.main(["promote", "--dataset", "profile"], adapter_factory=env.adapter)
    assert code == 1 and "REFUSED" in capsys.readouterr().out
    assert _tree(env.data) == before


def test_a_rehearsal_adapter_may_promote_into_a_scratch_root(env):
    ingest_dir, report = env.validated()
    env.approve(report, approved_by=REHEARSAL_APPROVER)
    meta = env.adapter(allow_rehearsal=True).promote("profile", ingest_dir)
    assert meta["approval"]["approved_by"] == REHEARSAL_APPROVER


def test_the_real_data_folder_needs_the_real_registry(env, monkeypatch):
    ingest_dir, report = env.validated()
    env.approve(report)  # a proper approval, but in a registry that is not the repository's
    monkeypatch.setattr(fmp, "DATA_ROOT", env.data)
    before = _tree(env.data)
    with pytest.raises(PromotionRefused, match="promoted into only under"):
        env.adapter().promote("profile", ingest_dir)
    monkeypatch.setattr(fmp, "REGISTRY_PATH", env.registry)
    with pytest.raises(PromotionRefused, match="never promotes into the repository's data folder"):
        env.adapter(allow_rehearsal=True).promote("profile", ingest_dir)
    assert _tree(env.data) == before
    assert env.adapter().promote("profile", ingest_dir)["build_id"]  # the real pair works


# ── MEDIUM #5 ─────────────────────────────────────────────────────────────────
@dataclass
class _Report:
    dropped: int
    reasons: dict


def _reporting_curate(responses):
    rows = _profile_rows(responses)
    _reporting_curate.last_report = _Report(dropped=3, reasons={"unresolved": 3})
    return rows


def test_the_curators_report_is_stored_in_the_build_record(env):
    env.curators = {"profile": Curator("profile", "lake", "reference/test_profile", 1, "t1", PROFILE_COLUMNS,
                                       _reporting_curate)}
    ingest_dir, report = env.validated()
    env.approve(report)
    meta = env.adapter().promote("profile", ingest_dir)
    record = json.loads((Path(meta["build_dir"]) / BUILD_META).read_text())
    assert record["curation"] == {"dropped": 3, "reasons": {"unresolved": 3}}


def test_a_curator_without_a_report_stores_none(env):
    ingest_dir, report = env.validated()
    env.approve(report)
    meta = env.adapter().promote("profile", ingest_dir)
    assert json.loads((Path(meta["build_dir"]) / BUILD_META).read_text())["curation"] is None


# ── streaming ────────────────────────────────────────────────────────────────
class _Lazy(dict):
    """A per-symbol mapping, like the price curator's, with a report filled as files are built."""

    def __init__(self, rows):
        super().__init__({f"symbol={r['symbol']}/part-0.parquet": [r] for r in rows})
        self.report = {"files_built": 0}

    def __getitem__(self, key):
        self.report["files_built"] += 1
        return super().__getitem__(key)


def _streaming(curate) -> Curator:
    return Curator("profile", "lake", "reference/test_profile", 1, "t1", PROFILE_COLUMNS, curate, streaming=True)


def test_streaming_writes_every_file_and_records_the_report_after_the_last(env):
    env.curators = {"profile": _streaming(lambda resp: _Lazy(_profile_rows(resp)["part-0.parquet"]))}
    ingest_dir, report = env.validated()
    env.approve(report)
    meta = env.adapter().promote("profile", ingest_dir)
    assert len(meta["files"]) == 4 and meta["rows"] == 4
    record = json.loads((Path(meta["build_dir"]) / BUILD_META).read_text())
    assert record["curation"] == {"files_built": 4}


def test_streaming_refusal_part_way_leaves_nothing_behind(env):
    def curate(resp):
        rows = _profile_rows(resp)["part-0.parquet"]
        rows[-1] = rows[-1] | {"raw_ref": "quarantine/fmp/elsewhere#nope"}  # the last file is bad
        return _Lazy(rows)

    env.curators = {"profile": _streaming(curate)}
    ingest_dir, report = env.validated()
    env.approve(report)
    before = {k: v for k, v in _tree(env.data).items() if v != "<dir>"}
    with pytest.raises(PromotionRefused, match="is not a response in this ingest"):
        env.adapter().promote("profile", ingest_dir)
    after = _tree(env.data)
    # No file was written and no build (nor its temporary sibling) is left; only the empty table folder
    # the build would have gone into remains.
    assert {k: v for k, v in after.items() if v != "<dir>"} == before
    assert not [k for k in after if "build=" in k]


def test_streaming_and_holding_give_the_same_files(env, tmp_path):
    ingest_dir, report = env.validated()
    env.approve(report)
    held = env.adapter().promote("profile", ingest_dir)
    other = Env(tmp_path / "second")
    other.curators = {"profile": _streaming(lambda resp: _profile_rows(resp))}
    ingest2, report2 = other.validated()
    other.approve(report2)
    streamed = other.adapter().promote("profile", ingest2)
    assert [f["rows"] for f in held["files"]] == [f["rows"] for f in streamed["files"]]
    assert held["build_id"] == env.adapter().promote("profile", ingest_dir)["build_id"]
    assert PROFILE.streaming is False


# ── bulk pacing (min_interval_s) ─────────────────────────────────────────────
def test_bulk_datasets_declare_a_five_minute_interval_and_others_none():
    cat = fmp.load_fmp_catalog()
    assert cat["eod_bulk"].min_interval_s == 300 and cat["income_statement_bulk"].min_interval_s == 300
    assert cat["splits"].min_interval_s == 0


@pytest.mark.parametrize("value", [-1, 3601, "300", True])
def test_min_interval_must_be_a_sane_number_of_seconds(tmp_path, value):
    from backtesting.providers.catalog import CatalogError, load_catalog

    rendered = f'"{value}"' if isinstance(value, str) else ("true" if value is True else value)
    p = tmp_path / "c.toml"
    p.write_text(f'schema_version = 1\nprovider = "x"\n[datasets.d]\npath = "d"\nmarkets = ["US"]\n'
                 f"min_interval_s = {rendered}\n", encoding="utf-8")
    with pytest.raises(CatalogError, match="min_interval_s"):
        load_catalog(p)


def test_the_adapter_paces_a_dataset_at_its_declared_interval(env, monkeypatch):
    """fetch wraps the transport in _Paced at max(adapter pace, dataset min_interval_s)."""
    seen = []

    class Spy(fmp._Paced):
        def __init__(self, transport, interval_s, sleep):
            seen.append(interval_s)
            super().__init__(transport, interval_s, sleep)

    monkeypatch.setattr(fmp, "_Paced", Spy)
    env.validated()  # fetches 'profile' (no declared interval)
    assert seen == [0.0]
    sleeps = []
    paced = fmp._Paced(type("T", (), {"get": lambda self, *a: None})(), 300.0, sleeps.append)
    paced.get("p", {}, 1)
    paced.get("p", {}, 1)
    assert len(sleeps) == 1 and 299 < sleeps[0] <= 300  # the first call waits for nothing, the second ~300 s
