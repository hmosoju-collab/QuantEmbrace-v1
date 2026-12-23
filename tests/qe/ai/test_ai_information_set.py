"""RUN_MANIFEST ``information_set``: every source's state is declared explicitly, an
unavailable source is never neutral or substituted, and recording it changes nothing else."""

from datetime import date, datetime, timedelta

import pandas as pd
from pinned_world import make_calendar, pin

from qe.ai.config import DataSourceConfig, ModelProfile, ResearchRunConfig
from qe.ai.corpus import Corpus, Document
from qe.ai.llm import FakeLLM
from qe.ai.orchestration import run_research
from qe.ai.orchestration.information_set import build_information_set
from qe.ai.orchestration.modes import MODES
from qe.ai.tools import ResearchData, ResearchDataAPI
from qe.config import DataConfig, RunConfig, StrategyConfig, UniverseConfig
from qe.journal import read_journal

BOOK = RunConfig(
    name="book",
    mode="sim",
    start_date=date(2024, 1, 1),
    end_date=date(2025, 6, 1),
    universe=UniverseConfig(symbols=None),
    data=DataConfig(lake_root="unused"),
    strategy=StrategyConfig(factor="delivery", top_n=40, k=10),
)
POS = 400


def _cfg(mode="FAST", data_source=None) -> ResearchRunConfig:
    return ResearchRunConfig(
        name="info",
        book_config="unused.yaml",
        research_mode=mode,
        quick_model=ModelProfile(model_id="fake-quick", tier="quick"),
        deep_model=ModelProfile(model_id="fake-deep", tier="deep"),
        max_symbols=2,
        data_source=DataSourceConfig(**data_source) if data_source else None,
    )


def _doc(symbol: str, known: datetime, fetched: datetime, category="RESULTS") -> Document:
    return Document(
        doc_id="doc-" + f"{abs(hash((symbol, known.isoformat()))) % 16**16:016x}",
        source="NSE_ANNOUNCEMENTS",
        symbol=symbol,
        category=category,
        headline="h",
        knowledge_ts=known,
        fetched_at=fetched,
        ingested_at=fetched,
        raw_sha256="0" * 64,
    )


def _api(panel, *, index_bars=None, corpus=None):
    return ResearchDataAPI(panel, POS, "NSE", index_bars or {}, corpus or Corpus())


def _info(panel, symbols, *, index_bars=None, corpus=None, mode="FAST", cfg=None):
    api = _api(panel, index_bars=index_bars, corpus=corpus)
    data = ResearchData(panel, "ds-test", index_bars or {}, corpus or Corpus())
    return build_information_set(
        cfg or _cfg(), api, data, make_calendar("t1"), 0, symbols, MODES[mode]
    ), api


def test_vix_absent_is_declared_not_loaded_never_neutral(synthetic_panel):
    info, _ = _info(synthetic_panel, ["S001"])
    v = info["vix"]
    assert v["status"] == "UNAVAILABLE_NOT_LOADED" and v["substituted"] is False
    assert "never treated as neutral" in v["treatment"]


def test_vix_that_ends_before_the_decision_date_is_stale(synthetic_panel):
    decision = synthetic_panel.date_at(POS)
    old = pd.Series([14.0, 15.0], index=[decision - timedelta(days=200), decision - timedelta(days=199)])
    info, _ = _info(synthetic_panel, ["S001"], index_bars={"INDIAVIX": old})
    v = info["vix"]
    assert v["status"] == "UNAVAILABLE_STALE" and v["latest_date"] == str(old.index[-1])
    assert str(decision) in v["reason"]


def test_vix_present_on_the_decision_date_is_available(synthetic_panel):
    decision = synthetic_panel.date_at(POS)
    cur = pd.Series([14.0, 15.0], index=[decision - timedelta(days=1), decision])
    info, _ = _info(synthetic_panel, ["S001"], index_bars={"INDIAVIX": cur})
    assert info["vix"]["status"] == "AVAILABLE"


def test_news_without_a_corpus_or_without_window_coverage_is_no_pit_coverage(synthetic_panel):
    info, _ = _info(synthetic_panel, ["S001"])
    assert info["news"]["status"] == "UNAVAILABLE_NO_PIT_COVERAGE"
    api = _api(synthetic_panel)
    cut = api.cutoff
    old = _doc("S001", cut - timedelta(days=90), cut - timedelta(days=60))  # PIT-safe but outside the window
    info, _ = _info(synthetic_panel, ["S001"], corpus=Corpus({"S001": (old,)}, "h"))
    n = info["news"]
    assert n["status"] == "UNAVAILABLE_NO_PIT_COVERAGE"
    assert "NOT evidence that there was no news" in n["reason"]
    assert n["per_symbol"]["S001"]["corpus_documents"] == 1 and n["per_symbol"]["S001"]["in_window"] == 0
    assert n["per_symbol"]["S001"]["latest_knowledge_ts"] is not None


def test_news_with_usable_pit_documents_is_available(synthetic_panel):
    cut = _api(synthetic_panel).cutoff
    doc = _doc("S001", cut - timedelta(days=3), cut - timedelta(days=2))
    info, _ = _info(synthetic_panel, ["S001", "S002"], corpus=Corpus({"S001": (doc,)}, "h"))
    n = info["news"]
    assert n["status"] == "AVAILABLE" and "1 of 2" in n["reason"]
    assert n["per_symbol"]["S001"]["usable_evidence_documents"] == 1
    assert n["per_symbol"]["S002"]["usable_evidence_documents"] == 0


def test_documents_fetched_after_the_cutoff_are_counted_and_not_usable(synthetic_panel):
    cut = _api(synthetic_panel).cutoff
    late = _doc("S001", cut - timedelta(days=3), cut + timedelta(days=2))
    info, _ = _info(synthetic_panel, ["S001"], corpus=Corpus({"S001": (late,)}, "h"))
    n = info["news"]
    assert n["status"] == "UNAVAILABLE_NO_PIT_COVERAGE"  # retrieval after the cutoff is not coverage
    assert n["per_symbol"]["S001"]["in_window_fetched_after_cutoff"] == 1
    assert n["per_symbol"]["S001"]["usable_evidence_documents"] == 0


def test_routine_filings_do_not_count_as_coverage(synthetic_panel):
    cut = _api(synthetic_panel).cutoff
    d = _doc("S001", cut - timedelta(days=3), cut - timedelta(days=2), category="ROUTINE_FILING")
    info, _ = _info(synthetic_panel, ["S001"], corpus=Corpus({"S001": (d,)}, "h"))
    assert info["news"]["status"] == "UNAVAILABLE_NO_PIT_COVERAGE"


def test_fundamentals_sentiment_and_mode_consumption_are_declared(synthetic_panel):
    fast, _ = _info(synthetic_panel, ["S001"], mode="FAST")
    assert fast["fundamentals"]["status"] == "UNAVAILABLE" and fast["sentiment"]["status"] == "UNAVAILABLE"
    assert fast["news"]["consumed_by_mode"] is False
    assert fast["analysts_not_run_in_mode"] == ["fundamental", "news", "sentiment"]
    std, _ = _info(synthetic_panel, ["S001"], mode="STANDARD")
    assert std["news"]["consumed_by_mode"] is True and std["analysts_not_run_in_mode"] == []
    for key in ("vix", "news", "fundamentals", "sentiment"):
        assert fast[key]["substituted"] is False


def test_price_and_calendar_declarations(synthetic_panel):
    info, api = _info(synthetic_panel, ["S001"])
    assert info["price"]["status"] == "AVAILABLE_UNPINNED" and info["price"]["dataset"] is None
    assert info["calendar"]["calendar_version"] == "t1" and len(info["calendar"]["calendar_digest"]) == 64
    assert info["information_cutoff"] == api.cutoff.isoformat()
    assert api.cutoff.tzinfo is not None and info["universe"] == ["S001"]


def test_run_manifest_carries_the_information_set_without_changing_the_run(tmp_path, synthetic_panel):
    data = ResearchData(synthetic_panel, "ds-test", {})
    res = run_research(
        _cfg(), as_of=synthetic_panel.date_at(POS), base_dir=tmp_path, book=BOOK, data=data, client=FakeLLM()
    )
    man = next(r["data"] for r in read_journal(res.journal_path) if r["type"] == "RUN_MANIFEST")
    info = man["information_set"]
    assert info["universe"] == man["symbols"]
    assert info["vix"]["status"] == "UNAVAILABLE_NOT_LOADED"
    assert info["news"]["status"] == "UNAVAILABLE_NO_PIT_COVERAGE"
    # analysts, scores and component statuses are exactly what FAST always produced
    sig = res.report.signals[0]
    assert sig.component_status["news"].value == "SKIPPED" and sig.news_score is None
    assert sig.component_status["technical"].value == "OK" and sig.ai_score == sig.technical_score


def test_pinned_run_declares_price_as_pit_safe(tmp_path, synthetic_lake, synthetic_panel):
    base = synthetic_lake.parent
    src = pin(base)
    res = run_research(_cfg(data_source=src), as_of=synthetic_panel.date_at(len(synthetic_panel.index) - 1), base_dir=base, book=BOOK, client=FakeLLM())
    man = next(r["data"] for r in read_journal(res.journal_path) if r["type"] == "RUN_MANIFEST")
    p = man["information_set"]["price"]
    assert p["status"] == "AVAILABLE_PIT_SAFE" and p["dataset"] == "lake" and p["snapshot_id"] == src["snapshot_id"]
    assert man["information_set"]["calendar"]["status"] == "AVAILABLE"


def test_summary_states_skipped_components_and_the_declared_information_set(tmp_path, synthetic_panel):
    from qe.ai.reporting import load_research_journal, render_summary

    data = ResearchData(synthetic_panel, "ds-test", {})
    res = run_research(
        _cfg(), as_of=synthetic_panel.date_at(POS), base_dir=tmp_path, book=BOOK, data=data, client=FakeLLM()
    )
    md = render_summary(load_research_journal(res.journal_path))
    assert "Not run (mode)" in md and "fundamental, news, sentiment" in md
    assert "## Declared information set" in md and "never treated as neutral" in md
    assert "| vix | UNAVAILABLE_NOT_LOADED |" in md and "| news | UNAVAILABLE_NO_PIT_COVERAGE |" in md
    assert "| corporate_actions | NOT_PINNED |" in md
