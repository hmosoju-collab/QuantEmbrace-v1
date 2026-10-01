"""Pinned research data source: dataset + snapshot + calendar, verified read-only, no fallback.

The corrected lake (backtest-data/lake_v2/nse-cal-v1, snapshot ds-55f743b2f32a4243) is
pinned by the research configs. These tests use a synthetic lake pinned the same way.
Every refusal must happen before an LLM client exists, name what was requested / expected /
found, and never fall back to the book's own (original) lake.
"""

from datetime import date, timedelta
import hashlib
from pathlib import Path
import shutil

from pinned_world import make_calendar, pin
import pytest
import yaml

from qe.ai.cli import main
from qe.ai.config import DataSourceConfig, ModelProfile, ResearchRunConfig
from qe.ai.orchestration import ResearchRunRefused, graph, run_research
from qe.ai.tools import datasource, pit
from qe.ai.tools.datasource import DataSourceRefused, load_calendar_or_refuse, verify_pinned_source
from qe.config import DataConfig, RunConfig, StrategyConfig, UniverseConfig
from qe.data.session_calendar import save_calendar
from qe.data.snapshot import verify_snapshot

REPO = Path(__file__).resolve().parents[3]


def _book(lake_root: str) -> RunConfig:
    return RunConfig(
        name="book",
        mode="sim",
        start_date=date(2024, 1, 1),
        end_date=date(2025, 6, 1),
        universe=UniverseConfig(symbols=None),
        data=DataConfig(lake_root=lake_root),
        strategy=StrategyConfig(factor="delivery", top_n=40, k=10),
    )


def _cfg(src: dict | None, backend: str = "fake") -> ResearchRunConfig:
    return ResearchRunConfig(
        name="pinned",
        book_config="unused.yaml",
        backend=backend,
        quick_model=ModelProfile(model_id="m-quick", tier="quick"),
        deep_model=ModelProfile(model_id="m-deep", tier="deep"),
        max_symbols=2,
        data_source=DataSourceConfig(**src) if src else None,
    )


@pytest.fixture()
def world(tmp_path, synthetic_lake, synthetic_panel):
    """base_dir with a pinned synthetic lake named 'lake' and its calendar 't1'."""
    base = synthetic_lake.parent
    return base, pin(base), synthetic_panel.date_at(len(synthetic_panel.index) - 1)


def _tree(root: Path) -> dict[str, str]:
    return {
        str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(root.rglob("*"))
        if p.is_file()
    }


def _verify(base, src):
    cal = load_calendar_or_refuse(src["calendar_version"], base)
    return verify_pinned_source(DataSourceConfig(**src), base, cal)


# --- verification ------------------------------------------------------------------------------


def test_a_valid_pinned_source_verifies_and_is_read_only(world):
    base, src, _ = world
    before = _tree(base / "lake")
    root = _verify(base, src)
    assert root == base / "lake"
    assert _tree(base / "lake") == before  # nothing written, no new snapshot manifest


def test_missing_dataset_directory_is_refused(world):
    base, src, _ = world
    with pytest.raises(DataSourceRefused, match="does not exist") as exc:
        _verify(base, {**src, "dataset": "nse-cal-v1", "lake_root": "backtest-data/lake_v2/nse-cal-v1"})
    msg = str(exc.value)
    assert "requested_dataset=nse-cal-v1" in msg and f"expected_snapshot={src['snapshot_id']}" in msg
    assert "actual=missing" in msg and "No fallback to the original lake" in msg


def test_dataset_name_must_match_the_directory(world):
    base, src, _ = world
    with pytest.raises(DataSourceRefused, match="does not name the dataset"):
        _verify(base, {**src, "dataset": "nse-cal-v1"})


def test_unknown_snapshot_id_is_refused_and_lists_what_exists(world):
    base, src, _ = world
    wrong = {**src, "snapshot_id": "ds-0000000000000000"}
    with pytest.raises(DataSourceRefused, match="unknown snapshot") as exc:
        _verify(base, wrong)
    assert src["snapshot_id"] in str(exc.value)  # "actual" names the snapshots really on disk


def test_a_modified_file_fails_full_verification(world):
    base, src, _ = world
    victim = next((base / "lake").rglob("part-0.parquet"))
    victim.write_bytes(victim.read_bytes() + b"\x00")
    with pytest.raises(DataSourceRefused, match="snapshot verification failed") as exc:
        _verify(base, src)
    assert "1 of" in str(exc.value) and "modified" in str(exc.value)


def test_a_missing_file_fails_full_verification(world):
    base, src, _ = world
    next((base / "lake").rglob("part-0.parquet")).unlink()
    with pytest.raises(DataSourceRefused, match="missing"):
        _verify(base, src)


def test_snapshot_built_with_a_different_calendar_is_refused(world):
    base, src, _ = world
    other = make_calendar("t1", holidays=frozenset({date(2026, 3, 31)}))  # same version label, new digest
    (base / "governance" / "calendars" / "nse-session-t1.json").unlink()
    save_calendar(other, base)
    with pytest.raises(DataSourceRefused, match="calendar mismatch"):
        _verify(base, src)


def test_calendar_loader_refuses_a_tampered_file(world):
    base, _, _ = world
    path = base / "governance" / "calendars" / "nse-session-t1.json"
    path.write_text(path.read_text().replace('"TEST_SESSION"', '"EDITED"', 1))
    with pytest.raises(DataSourceRefused, match="digest mismatch"):
        load_calendar_or_refuse("t1", base)


# --- run_research on the pinned source ------------------------------------------------------------


def test_dry_run_resolves_pinned_dataset_snapshot_calendar_and_staleness(world, monkeypatch):
    base, src, last = world
    cfg = _cfg(src)
    cal = graph.load_session_calendar("t1", base)
    # book lake_root points at a directory that does NOT exist: the pinned source is used instead
    data, api, stale = graph.resolve_research_data(cfg, _book("original-lake"), last, base, None, cal)
    assert api.decision_date == last and stale == 0
    assert data.snapshot_id == src["snapshot_id"]
    assert (cal.version, cfg.data_source.dataset) == ("t1", "lake")
    assert not (base / "journals").exists()  # resolve only: no journal, no client


def test_full_fake_run_records_dataset_snapshot_and_calendar_and_writes_nothing_to_the_artifact(world):
    base, src, last = world
    before = _tree(base / "lake")
    res = run_research(_cfg(src), as_of=last, base_dir=base, book=_book("original-lake"))
    assert _tree(base / "lake") == before  # the corrected artifact is consumed read-only
    from qe.journal import read_journal

    recs = list(read_journal(res.journal_path))
    man = next(r["data"] for r in recs if r["type"] == "RUN_MANIFEST")
    assert man["data_source"]["dataset"] == "lake" and man["data_snapshot_id"] == src["snapshot_id"]
    assert man["data_freshness"]["calendar_version"] == "t1"
    assert man["data_freshness"]["staleness_trading_days"] == 0
    assert res.report.data_snapshot_id == src["snapshot_id"]


def test_pinned_failure_never_falls_back_to_the_book_lake(world, monkeypatch, made_clients):
    base, src, last = world
    shutil.copytree(base / "lake", base / "original-lake")  # a perfectly good "original" lake
    victim = next((base / "lake").rglob("part-0.parquet"))
    victim.write_bytes(b"corrupt")
    seen: list[Path] = []
    real = pit.resolve_panel_files
    monkeypatch.setattr(pit, "resolve_panel_files", lambda root, *a, **k: (seen.append(Path(root)), real(root, *a, **k))[1])
    with pytest.raises(ResearchRunRefused, match="pinned research data source refused"):
        run_research(_cfg(src), as_of=last, base_dir=base, book=_book("original-lake"))
    assert not any("original-lake" in str(p) for p in seen)  # the original lake was never read
    assert seen == []  # not even the pinned lake was read: verification failed first
    assert made_clients == []


def test_a_real_backend_without_a_data_source_is_refused(world, made_clients):
    base, _, last = world
    with pytest.raises(ResearchRunRefused, match="requires a data_source"):
        run_research(
            _cfg(None, backend="anthropic"),
            as_of=last,
            base_dir=base,
            book=_book("lake"),
            allow_spend=True,
        )
    assert made_clients == []


def test_staleness_on_the_pinned_artifact_still_refuses_with_the_spend_flag(world, made_clients):
    base, src, last = world
    with pytest.raises(ResearchRunRefused, match="materially stale"):
        run_research(
            _cfg(src, backend="anthropic"),
            as_of=last + timedelta(days=45),
            base_dir=base,
            book=_book("original-lake"),
            allow_spend=True,
        )
    assert made_clients == []


def test_a_snapshot_is_never_created_in_the_pinned_artifact(world):
    base, src, last = world
    snaps = sorted(p.name for p in (base / "lake" / "_snapshots").glob("*.json"))
    graph.resolve_research_data(
        _cfg(src), _book("x"), last, base, None, graph.load_session_calendar("t1", base)
    )
    assert sorted(p.name for p in (base / "lake" / "_snapshots").glob("*.json")) == snaps
    manifest = datasource.load_manifest(base / "lake", src["snapshot_id"])
    assert verify_snapshot(base / "lake", manifest) == []


# --- CLI + fusion read the same pinned artifact ------------------------------------------------------


def _cli_world(base: Path, src: dict) -> str:
    (base / "configs").mkdir()
    book = {
        "name": "delivery-book-paper",
        "mode": "paper",
        "start_date": "2024-01-01",
        "end_date": "2027-12-31",
        "universe": {"market": "NSE", "segment": "EQ", "symbols": None},
        "data": {"lake_root": "does-not-exist", "interval": "1d"},  # the book's own lake: absent
        "strategy": {"kind": "factor_book", "factor": "delivery", "top_n": 40, "k": 10},
    }
    ai = {
        "name": "pinned-cli",
        "book_config": "configs/book.yaml",
        "research_mode": "FAST",
        "backend": "fake",
        "quick_model": {"model_id": "fake-quick", "tier": "quick"},
        "deep_model": {"model_id": "fake-deep", "tier": "deep"},
        "max_symbols": 2,
        "data_source": src,
    }
    (base / "configs" / "book.yaml").write_text(yaml.safe_dump(book))
    (base / "configs" / "ai.yaml").write_text(yaml.safe_dump(ai))
    (base / "configs" / "research_fusion.yaml").write_text(
        (REPO / "configs" / "research_fusion.yaml").read_text()
    )
    return "configs/ai.yaml"


def test_cli_research_and_fusion_use_the_pinned_artifact_and_fusion_refuses_after_tampering(world, capsys):
    base, src, last = world
    cfg = _cli_world(base, src)
    assert main(["research", "--config", cfg, "--as-of", last.isoformat(), "--base-dir", str(base)]) == 0
    journal = sorted((base / "journals" / "ai").glob("*.jsonl"))[0]
    argv = ["fuse", "--research", str(journal.relative_to(base)), "--base-dir", str(base)]
    assert main(argv) == 0  # fusion loads the SAME pinned artifact (the book's own lake does not exist)
    capsys.readouterr()
    next((base / "lake").rglob("part-0.parquet")).write_bytes(b"tampered")
    assert main(argv) == 2
    assert "pinned research data source refused" in capsys.readouterr().err


def test_committed_real_configs_pin_the_corrected_artifact():
    for name in ("qe_ai_research_anthropic.yaml", "qe_ai_research_bedrock.yaml"):
        cfg = ResearchRunConfig.from_yaml(REPO / "configs" / name)
        src = cfg.data_source
        assert src is not None
        assert (src.dataset, src.lake_root) == ("nse-cal-v1", "backtest-data/lake_v2/nse-cal-v1")
        assert src.snapshot_id == "ds-55f743b2f32a4243" and src.calendar_version == "v1"
    # the fake default config is unchanged (no pinned source), so its hash did not move
    assert ResearchRunConfig.from_yaml(REPO / "configs" / "qe_ai_research.yaml").data_source is None


@pytest.fixture()
def made_clients(monkeypatch) -> list[str]:
    made: list[str] = []

    def factory(cfg, *, allow_spend, runtime_client=None):
        made.append(cfg.backend)
        raise AssertionError("no LLM client may be created on a refused run")

    monkeypatch.setattr(graph, "build_client", factory)
    return made
