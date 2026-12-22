"""The curator registry (``fmp/curators.py``) and the guards of ``scripts/backtest/fmp_build_all.py`` (ADR-055).

The guards matter most: a dress rehearsal must never reach the real lake or the real registry."""

from __future__ import annotations

import importlib.util
from pathlib import Path
import sys

from backtesting.providers import fmp
from backtesting.providers.fmp.curators import (
    CURATORS,
    PROFILE_BULK,
    LakeCurators,
    all_curators,
    curator_names,
)
from backtesting.providers.registry import PromotionRefused
import pytest

_SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "backtest" / "fmp_build_all.py"


@pytest.fixture(scope="module")
def build_all():
    spec = importlib.util.spec_from_file_location("fmp_build_all", _SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules["fmp_build_all"] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def real(tmp_path, monkeypatch):
    """A stand-in 'real' data folder and registry, so no test can touch the repository's."""
    root = tmp_path / "real-data"
    gov = tmp_path / "repo" / "governance" / "providers"
    root.mkdir()
    gov.mkdir(parents=True)
    registry = gov / "fmp-datasets.toml"
    registry.write_text('schema_version = 1\nprovider = "fmp"\n', encoding="utf-8")
    monkeypatch.setattr(fmp, "DATA_ROOT", root)
    monkeypatch.setattr(fmp, "REGISTRY_PATH", registry)
    return root, registry


def _rehearsal_registry(path: Path, approver: str) -> Path:
    path.write_text(
        'schema_version = 1\nprovider = "fmp"\n\n[datasets.splits]\ntrust_state = "PROMOTED"\n'
        'backtest_eligible = false\neligibility_note = "x"\n'
        'gate_report = "quarantine/fmp/dataset=splits/ingest_date=2026-12-22/_gate_report.json"\n'
        f'gate_report_sha256 = "{"0" * 64}"\napproved_by = "{approver}"\napproved_on = 2026-12-22\n',
        encoding="utf-8")
    return path


# ── registry of curators ──────────────────────────────────────────────────────
def test_curator_names_cover_every_module_without_reading_a_lake():
    names = curator_names()
    assert PROFILE_BULK in names
    for expected in ("splits", "splits_in", "dividends", "dividends_in", "earnings", "delisted_companies",
                     "symbol_changes", "sp500_constituent", "sp500_constituent_history", "income_statement",
                     "income_statement_in", "income_statement_bulk", "eod_full"):
        assert expected in names


def test_every_curated_dataset_is_in_the_catalog():
    assert curator_names() <= set(fmp.load_fmp_catalog())


def test_all_curators_carry_the_instrument_build_in_their_version():
    from backtesting.instrument_resolver import InstrumentResolver

    resolver = InstrumentResolver.from_rows([], build_id="abc123")
    from backtesting import pit

    out = all_curators(resolver, names_only=True)
    assert out[PROFILE_BULK] is CURATORS[PROFILE_BULK]
    for name, curator in out.items():
        assert curator.dataset == name
        if name != PROFILE_BULK and name not in ("delisted_companies", "symbol_changes", "sp500_constituent"):
            assert "instruments=abc123" in curator.version, name
    assert pit  # the names-only path imports pit, not qe


def test_lake_curators_list_names_without_an_instrument_master(tmp_path):
    lake = LakeCurators(tmp_path)
    assert "splits" in lake and "nonsense" not in lake
    assert len(lake) == len(curator_names())
    assert lake[PROFILE_BULK] is CURATORS[PROFILE_BULK]  # needs no instrument master


def test_lake_curators_refuse_a_mapped_dataset_without_an_instrument_master(tmp_path):
    with pytest.raises(PromotionRefused, match="Build the instrument master first"):
        LakeCurators(tmp_path)["splits"]
    with pytest.raises(PromotionRefused, match="no data root"):
        LakeCurators(None)["splits"]
    with pytest.raises(KeyError):
        LakeCurators(tmp_path)["nonsense"]


# ── build-all guards ──────────────────────────────────────────────────────────
def test_real_root_needs_the_real_registry(build_all, real, tmp_path):
    root, registry = real
    other = tmp_path / "elsewhere.toml"
    other.write_text('schema_version = 1\nprovider = "fmp"\n', encoding="utf-8")
    with pytest.raises(build_all.Refused, match="only under the real registry"):
        build_all.check_roots(root, other)
    with pytest.raises(build_all.Refused):
        build_all.check_roots(root / "lake", other)  # inside the real folder counts too
    assert build_all.check_roots(root, registry) == "real"


def test_rehearsal_approvals_never_meet_the_real_folder(build_all, real):
    root, registry = real
    _rehearsal_registry(registry, build_all.REHEARSAL_APPROVER)
    with pytest.raises(build_all.Refused, match="dress-rehearsal approvals"):
        build_all.check_roots(root, registry)


def test_real_registry_with_rehearsal_approvals_is_refused_even_for_a_scratch_root(build_all, real, tmp_path):
    _, registry = real
    _rehearsal_registry(registry, build_all.REHEARSAL_APPROVER)
    with pytest.raises(build_all.Refused, match="restore it from git"):
        build_all.check_roots(tmp_path / "scratch", registry)


def test_scratch_root_with_scratch_registry_is_a_rehearsal(build_all, real, tmp_path):
    reg = _rehearsal_registry(tmp_path / "r.toml", build_all.REHEARSAL_APPROVER)
    assert build_all.check_roots(tmp_path / "scratch", reg) == "rehearsal"


def test_rehearsal_registry_is_never_written_under_governance(build_all, real, tmp_path):
    _, registry = real
    with pytest.raises(build_all.Refused):
        build_all.rehearsal_registry(tmp_path / "scratch", registry)
    with pytest.raises(build_all.Refused, match="governance"):
        build_all.rehearsal_registry(tmp_path / "scratch", build_all._REPO / "governance" / "x.toml")


def test_rehearsal_registry_refuses_to_overwrite(build_all, real, tmp_path):
    existing = tmp_path / "r.toml"
    existing.write_text("", encoding="utf-8")
    with pytest.raises(build_all.Refused, match="exists"):
        build_all.rehearsal_registry(tmp_path / "scratch", existing)


def test_rehearsal_root_must_be_outside_the_real_folder_and_new(build_all, real, tmp_path):
    root, _ = real
    with pytest.raises(build_all.Refused, match="outside"):
        build_all.stage_rehearsal_root(root / "scratch")
    used = tmp_path / "used"
    used.mkdir()
    (used / "f").write_text("x", encoding="utf-8")
    with pytest.raises(build_all.Refused, match="not empty"):
        build_all.stage_rehearsal_root(used)


def test_the_rehearsal_approver_is_accepted_by_the_registry_parser(build_all, tmp_path):
    """The placeholder must parse (so a rehearsal can run) — the guards above are what keep it out."""
    from backtesting.providers.registry import load_registry

    reg = _rehearsal_registry(tmp_path / "r.toml", build_all.REHEARSAL_APPROVER)
    assert load_registry(reg)["splits"].approved_by == build_all.REHEARSAL_APPROVER


def test_step_four_excludes_profile_and_reference_datasets(build_all):
    data = build_all.data_datasets()
    assert PROFILE_BULK not in data and not set(build_all.REFERENCE) & set(data)
    assert data.index("splits") < data.index("income_statement") < data.index("eod_full")
