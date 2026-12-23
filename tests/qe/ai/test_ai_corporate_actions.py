"""Corporate-action detection, the versioned ledger, and evidence windows that span an action.

The price lakes hold raw closes, so a split is a one-day crash. Detection flags it from the
data, research tools OMIT (never adjust) metrics whose look-back crosses it, and every
omission is declared. A ledger is pinned to the snapshot it was detected on.
"""

from datetime import date
import hashlib
import json
from pathlib import Path

from pinned_world import pin
import pytest

from qe.ai.config import DataSourceConfig, ModelProfile, ResearchRunConfig
from qe.ai.corpus import Corpus
from qe.ai.llm import FakeLLM
from qe.ai.orchestration import run_research
from qe.ai.orchestration.information_set import build_information_set
from qe.ai.orchestration.modes import MODES
from qe.ai.tools import ResearchData, ResearchDataAPI, regime, risk, risk_metrics, technical
from qe.ai.tools.corporate_actions import (
    CorporateAction,
    CorporateActionLedger,
    LedgerError,
    detect,
    ledger_path,
    read_ledger,
    save_ledger,
)
from qe.ai.tools.datasource import DataSourceRefused, load_ledger_or_refuse
from qe.config import DataConfig, RunConfig, StrategyConfig, UniverseConfig
from qe.data.panel import Panel
from qe.journal import read_journal

REPO = Path(__file__).resolve().parents[3]
POS = 450
EX_ROW = 300  # inside the 252-row window from POS, outside the 63-row one


def _split(panel: Panel, sym: str, row: int, ratio: float, *, volume_follows: bool = True) -> Panel:
    close, turn = panel.close.copy(), panel.turnover.copy()
    close.iloc[row:, close.columns.get_loc(sym)] *= ratio
    if not volume_follows:  # keep traded VOLUME unchanged (turnover scales with price)
        turn.iloc[row:, turn.columns.get_loc(sym)] *= ratio
    return Panel(close=close, turnover=turn, delivery=panel.delivery)


def _vol(p: Panel):
    return p.turnover / p.close


def _led(panel: Panel, sym: str = "S001", snapshot: str = "ds-0123456789abcdef"):
    acts = detect(panel.close, _vol(panel))
    return CorporateActionLedger("t1", snapshot, acts), acts


def _api(panel: Panel, ledger=None) -> ResearchDataAPI:
    return ResearchDataAPI(panel, POS, "NSE", {}, Corpus(), ledger)


# --- detection ------------------------------------------------------------------------


def test_a_split_with_volume_corroboration_is_high_confidence(synthetic_panel):
    p = _split(synthetic_panel, "S001", EX_ROW, 0.2)
    acts = detect(p.close, _vol(p))
    a = [x for x in acts if x.symbol == "S001"]
    assert len(a) == 1
    assert a[0].ex_date == p.date_at(EX_ROW) and a[0].snapped_ratio == 0.2
    assert (a[0].kind, a[0].confidence) == ("SPLIT_OR_BONUS", "HIGH")
    assert a[0].volume_ratio is not None and a[0].volume_ratio > 2.5
    assert [x.symbol for x in acts] == ["S001"]  # nothing else is flagged


def test_a_clean_ratio_without_volume_support_is_medium(synthetic_panel):
    p = _split(synthetic_panel, "S001", EX_ROW, 0.5, volume_follows=False)
    (a,) = detect(p.close, _vol(p))
    assert (a.snapped_ratio, a.confidence) == (0.5, "MEDIUM")


def test_a_consolidation_is_detected(synthetic_panel):
    p = _split(synthetic_panel, "S002", EX_ROW, 5.0)  # price x5, so volume /5
    (a,) = detect(p.close, _vol(p))
    assert (a.kind, a.snapped_ratio, a.confidence) == ("CONSOLIDATION", 5.0, "HIGH")


def test_ordinary_moves_and_non_clean_ratios_are_not_flagged(synthetic_panel):
    p = _split(synthetic_panel, "S001", EX_ROW, 0.9)  # -10%
    assert detect(p.close, _vol(p)) == []
    p = _split(synthetic_panel, "S001", EX_ROW, 0.4)  # -60%, not a clean ratio
    assert detect(p.close, _vol(p)) == []


def test_a_market_wide_crash_is_not_a_corporate_action(synthetic_panel):
    close = synthetic_panel.close.copy()
    close.iloc[EX_ROW:, :] *= 0.5  # every symbol halves on the same day
    p = Panel(close=close, turnover=synthetic_panel.turnover, delivery=synthetic_panel.delivery)
    assert detect(p.close, _vol(p)) == []


def test_multiple_actions_for_one_symbol(synthetic_panel):
    p = _split(synthetic_panel, "S001", 200, 0.5)
    p = _split(p, "S001", 350, 0.1)
    acts = [a for a in detect(p.close, _vol(p)) if a.symbol == "S001"]
    assert [a.ex_date for a in acts] == [p.date_at(200), p.date_at(350)]


# --- the ledger -------------------------------------------------------------------------


def test_ledger_roundtrip_digest_and_immutability(synthetic_panel, tmp_path):
    led, _ = _led(_split(synthetic_panel, "S001", EX_ROW, 0.2))
    path = save_ledger(led, tmp_path)
    assert path == ledger_path("t1", tmp_path)
    back = read_ledger(path)
    assert back.digest == led.digest and [a.symbol for a in back.entries] == ["S001"]
    with pytest.raises(FileExistsError):
        save_ledger(led, tmp_path)
    raw = json.loads(path.read_text())
    raw["entries"][0]["confidence"] = "MEDIUM"
    with pytest.raises(LedgerError, match="digest mismatch"):
        CorporateActionLedger.from_json(raw)


def test_a_different_snapshot_or_version_changes_the_digest(synthetic_panel):
    p = _split(synthetic_panel, "S001", EX_ROW, 0.2)
    a, _ = _led(p, snapshot="ds-0123456789abcdef")
    b, _ = _led(p, snapshot="ds-fedcba9876543210")
    assert a.digest != b.digest


def test_spanning_is_strictly_after_the_anchor_and_up_to_the_decision_date():
    a = CorporateAction("X", date(2026, 1, 14), 0.2, 0.2, "SPLIT_OR_BONUS", "HIGH", 100, 20, 5.0, 0.0)
    led = CorporateActionLedger("t", "ds-0123456789abcdef", [a])
    assert led.spanning("X", date(2026, 1, 13), date(2026, 9, 30)) == [a]  # starts before the event
    assert led.spanning("X", date(2026, 1, 14), date(2026, 9, 30)) == []  # window starts ON ex-date: one basis
    assert led.spanning("X", date(2025, 1, 1), date(2026, 1, 13)) == []  # ends before the event
    assert led.spanning("Y", date(2025, 1, 1), date(2026, 9, 30)) == []


def test_pinned_ledger_loader_refuses_missing_wrong_snapshot_and_tampered(synthetic_panel, tmp_path):
    led, _ = _led(_split(synthetic_panel, "S001", EX_ROW, 0.2), snapshot="ds-0123456789abcdef")
    with pytest.raises(DataSourceRefused, match="no corporate-action ledger"):
        load_ledger_or_refuse("t1", tmp_path, "ds-0123456789abcdef")
    path = save_ledger(led, tmp_path)
    assert load_ledger_or_refuse("t1", tmp_path, "ds-0123456789abcdef").digest == led.digest
    with pytest.raises(DataSourceRefused, match="not detected on the pinned snapshot"):
        load_ledger_or_refuse("t1", tmp_path, "ds-fedcba9876543210")
    path.write_text(path.read_text().replace('"HIGH"', '"MEDIUM"', 1))
    with pytest.raises(DataSourceRefused, match="digest mismatch"):
        load_ledger_or_refuse("t1", tmp_path, "ds-0123456789abcdef")


# --- research tools: omit, declare, never adjust -------------------------------------------


def test_technical_omits_only_windows_that_span_the_action_and_declares_it(synthetic_panel):
    p = _split(synthetic_panel, "S001", EX_ROW, 0.2)
    led, _ = _led(p)
    ids = {e.evidence_id: e for e in technical(_api(p, led), "S001").evidence}
    for gone in ("tech.ret_252d", "tech.sma200_gap", "tech.dd_252d"):
        assert gone not in ids
    for kept in ("tech.ret_21d", "tech.ret_63d", "tech.sma50_gap", "tech.rsi14", "tech.vol_63d"):
        assert kept in ids
    decl = ids["tech.corp_action"]
    assert decl.value.startswith(f"ex {p.date_at(EX_ROW)} x0.19") and " HIGH | omitted" in decl.value
    assert "omitted: ret_252d,sma200_gap,dd_252d" in decl.value
    assert "never adjusted" in decl.summary


def test_without_a_ledger_nothing_is_omitted_and_behaviour_is_unchanged(synthetic_panel):
    p = _split(synthetic_panel, "S001", EX_ROW, 0.2)
    ids = {e.evidence_id for e in technical(_api(p, None), "S001").evidence}
    assert {"tech.ret_252d", "tech.dd_252d", "tech.sma200_gap"} <= ids
    assert "tech.corp_action" not in ids


def test_an_unaffected_symbol_is_untouched_by_another_symbols_action(synthetic_panel):
    p = _split(synthetic_panel, "S001", EX_ROW, 0.2)
    led, _ = _led(p)
    plain = {e.evidence_id: e.value for e in technical(_api(synthetic_panel, None), "S002").evidence}
    with_led = {e.evidence_id: e.value for e in technical(_api(p, led), "S002").evidence}
    assert plain == with_led and "tech.corp_action" not in with_led


def test_risk_metrics_omit_volatility_and_drawdown_that_span_the_action(synthetic_panel):
    p = _split(synthetic_panel, "S001", EX_ROW, 0.2)
    led, _ = _led(p)
    m = risk_metrics(_api(p, led), "S001")
    assert m.max_dd_252d is None and m.omitted == ("max_dd_252d",)  # 63-row vol window is clear
    assert m.vol_63d is not None
    ids = {e.evidence_id for e in risk(_api(p, led), "S001").evidence}
    assert "risk.corp_action" in ids and "risk.max_dd_252d" not in ids
    late = _split(synthetic_panel, "S001", 420, 0.2)  # inside the 63-row window too
    led2, _ = _led(late)
    m2 = risk_metrics(_api(late, led2), "S001")
    assert set(m2.omitted) == {"vol_63d", "max_dd_252d"}


def test_regime_proxy_masks_the_action_day_instead_of_counting_a_market_move(synthetic_panel):
    p = _split(synthetic_panel, "S001", EX_ROW, 0.2)
    led, _ = _led(p)
    raw, _ = regime(_api(p, None))
    masked, _ = regime(_api(p, led))
    rid = {e.evidence_id: e.value for e in masked.evidence}
    assert rid.get("regime.actions_masked") == 1
    assert "regime.actions_masked" not in {e.evidence_id for e in raw.evidence}
    a = {e.evidence_id: e.value for e in raw.evidence}["regime.proxy_vs_sma200"]
    b = rid["regime.proxy_vs_sma200"]
    assert a != b  # a one-day -80% in a member no longer drags the equal-weight proxy


# --- manifest declaration + pinned loading --------------------------------------------------------

BOOK = RunConfig(
    name="book",
    mode="sim",
    start_date=date(2024, 1, 1),
    end_date=date(2025, 6, 1),
    universe=UniverseConfig(symbols=None),
    data=DataConfig(lake_root="unused"),
    strategy=StrategyConfig(factor="delivery", top_n=40, k=10),
)


def _cfg(src=None) -> ResearchRunConfig:
    return ResearchRunConfig(
        name="ca",
        book_config="unused.yaml",
        quick_model=ModelProfile(model_id="fake-quick", tier="quick"),
        deep_model=ModelProfile(model_id="fake-deep", tier="deep"),
        max_symbols=2,
        data_source=DataSourceConfig(**src) if src else None,
    )


def test_information_set_declares_the_ledger_or_its_absence(synthetic_panel):
    p = _split(synthetic_panel, "S001", EX_ROW, 0.2)
    led, _ = _led(p)
    from pinned_world import make_calendar

    def info(ledger):
        api = _api(p, ledger)
        data = ResearchData(p, "ds-test", {}, Corpus(), ledger)
        return build_information_set(_cfg(), api, data, make_calendar("t1"), 0, ["S001", "S002"], MODES["FAST"])

    none = info(None)["corporate_actions"]
    assert none["status"] == "NOT_PINNED" and "NOT checked" in none["reason"]
    have = info(led)["corporate_actions"]
    assert have["status"] == "AVAILABLE" and have["ledger_digest"] == led.digest
    assert have["per_symbol_actions_in_252_row_window"]["S002"] == []
    (hit,) = have["per_symbol_actions_in_252_row_window"]["S001"]
    assert hit["confidence"] == "HIGH" and hit["ex_date"] == p.date_at(EX_ROW).isoformat()


def test_pinned_run_loads_the_ledger_detected_on_its_snapshot(synthetic_lake, synthetic_panel):
    base = synthetic_lake.parent
    src = pin(base)
    led, _ = _led(synthetic_panel, snapshot=src["snapshot_id"])
    led = CorporateActionLedger("c1", src["snapshot_id"], led.entries)
    save_ledger(led, base)
    last = synthetic_panel.date_at(len(synthetic_panel.index) - 1)
    res = run_research(
        _cfg({**src, "corporate_actions": "c1"}), as_of=last, base_dir=base, book=BOOK, client=FakeLLM()
    )
    man = next(r["data"] for r in read_journal(res.journal_path) if r["type"] == "RUN_MANIFEST")
    assert man["information_set"]["corporate_actions"]["ledger_digest"] == led.digest
    # a ledger detected on a different snapshot is refused, never silently used
    other = CorporateActionLedger("c2", "ds-fedcba9876543210", led.entries)
    save_ledger(other, base)
    from qe.ai.orchestration import ResearchRunRefused

    with pytest.raises(ResearchRunRefused, match="not detected on the pinned snapshot"):
        run_research(
            _cfg({**src, "corporate_actions": "c2"}), as_of=last, base_dir=base, book=BOOK, client=FakeLLM()
        )


def test_the_new_optional_field_does_not_move_existing_config_hashes():
    base = _cfg({"dataset": "d", "lake_root": "d", "snapshot_id": "ds-0123456789abcdef", "calendar_version": "v1"})
    with_pin = _cfg({"dataset": "d", "lake_root": "d", "snapshot_id": "ds-0123456789abcdef",
                     "calendar_version": "v1", "corporate_actions": "v1"})  # fmt: skip
    assert "corporate_actions" not in json.dumps(base.model_dump(mode="json", exclude_none=True))
    assert base.config_hash() != with_pin.config_hash()  # a pin is part of the identity when set


# --- the committed real ledger ---------------------------------------------------------------------


def test_committed_ledger_v1_is_intact_and_has_the_known_events():
    led = read_ledger(ledger_path("v1", REPO))  # re-checks the digest
    assert led.source_snapshot_id == "ds-55f743b2f32a4243"
    assert led.provenance["authoritative_actions_feed_consulted"] is False
    k = [a for a in led.for_symbol("KOTAKBANK") if a.ex_date == date(2026, 1, 14)]
    b = [a for a in led.for_symbol("BAJFINANCE") if a.ex_date == date(2025, 6, 16)]
    assert len(k) == 1 and (k[0].snapped_ratio, k[0].confidence) == (0.2, "HIGH")
    assert len(b) == 1 and (b[0].snapped_ratio, b[0].confidence) == (0.1, "HIGH")
    assert led.for_symbol("BHARTIARTL") == []
    assert hashlib.sha256(ledger_path("v1", REPO).read_bytes()).hexdigest()  # file readable


def test_committed_real_configs_pin_the_ledger():
    for name in ("qe_ai_research_anthropic.yaml", "qe_ai_research_bedrock.yaml"):
        cfg = ResearchRunConfig.from_yaml(REPO / "configs" / name)
        assert cfg.data_source is not None and cfg.data_source.corporate_actions == "v1"
