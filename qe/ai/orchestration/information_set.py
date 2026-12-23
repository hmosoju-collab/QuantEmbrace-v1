"""The declared information set of one research run (RUN_MANIFEST ``information_set``).

Records, per source, whether it was available for the decision date and why not,
using an explicit status vocabulary. Purely descriptive: it reads what the run
already loaded and changes no analyst, prompt, score or evidence. An unavailable
source is declared unavailable — it is never converted into a neutral value, never
substituted, and the declaration says so.

Statuses
  AVAILABLE_PIT_SAFE            pinned, verified, within the freshness rule
  AVAILABLE_UNPINNED            available but not from a pinned artifact (tests / legacy)
  AVAILABLE                     present at the decision date
  UNAVAILABLE_STALE             a series exists but does not reach the decision date
  UNAVAILABLE_NOT_LOADED        the source was not part of the loaded data
  UNAVAILABLE_NO_PIT_COVERAGE   no documents with point-in-time coverage for the universe/window
  UNAVAILABLE                   no source exists
"""

from datetime import timedelta
from typing import Any

from qe.ai.config import ResearchRunConfig
from qe.ai.orchestration.modes import ModeSpec
from qe.ai.tools import ResearchData, ResearchDataAPI
from qe.data.session_calendar import SessionCalendar

NEWS_LOOKBACK_DAYS = 30  # the window the news tool reads (qe.ai.tools.documents)
NEUTRAL_RULE = "an unavailable source is excluded; it is never treated as neutral evidence"


def _vix(api: ResearchDataAPI, data: ResearchData) -> dict[str, Any]:
    series = data.index_bars.get("INDIAVIX")
    base = {"treatment": "omitted from regime evidence; " + NEUTRAL_RULE, "substituted": False}
    if series is None or len(series) == 0:
        return {
            "status": "UNAVAILABLE_NOT_LOADED",
            "reason": "no INDIAVIX series in the loaded data",
            "latest_date": None,
            **base,
        }
    latest = max(series.index)
    if api.index_series("INDIAVIX") is None:
        return {
            "status": "UNAVAILABLE_STALE",
            "reason": f"series ends {latest}; no bar on decision date {api.decision_date}",
            "latest_date": str(latest),
            **base,
        }
    return {"status": "AVAILABLE", "reason": "", "latest_date": str(latest), **base}


def _news(api: ResearchDataAPI, symbols: list[str], mode: ModeSpec) -> dict[str, Any]:
    floor = api.cutoff - timedelta(days=NEWS_LOOKBACK_DAYS)
    per_symbol: dict[str, Any] = {}
    covered = 0
    for s in symbols:
        docs = api.corpus.documents.get(s, ())
        win = [d for d in docs if floor < d.knowledge_ts <= api.cutoff]
        late = [d for d in win if d.fetched_at > api.cutoff]
        usable = [d for d in win if d.fetched_at <= api.cutoff and d.category != "ROUTINE_FILING"]
        covered += bool(usable)
        per_symbol[s] = {
            "corpus_documents": len(docs),
            "latest_knowledge_ts": max(d.knowledge_ts for d in docs).isoformat() if docs else None,
            "in_window": len(win),
            "usable_evidence_documents": len(usable),
            "in_window_fetched_after_cutoff": len(late),
        }
    if not api.corpus.loaded:
        status, reason = "UNAVAILABLE_NO_PIT_COVERAGE", "no curated corpus loaded"
    elif covered == 0:
        status = "UNAVAILABLE_NO_PIT_COVERAGE"
        reason = (
            f"no usable point-in-time documents in the {NEWS_LOOKBACK_DAYS}-day window for the "
            "universe; the corpus does not record fetch coverage, so absence is NOT evidence "
            "that there was no news"
        )
    else:
        status = "AVAILABLE"
        reason = f"{covered} of {len(symbols)} symbols have usable PIT documents"
    return {
        "status": status,
        "reason": reason,
        "window_days": NEWS_LOOKBACK_DAYS,
        "consumed_by_mode": "news" in mode.analysts,
        "per_symbol": per_symbol,
        "corpus_hash": api.corpus.corpus_hash,
        "treatment": NEUTRAL_RULE,
        "substituted": False,
    }


def _actions(api: ResearchDataAPI, symbols: list[str]) -> dict[str, Any]:
    led = api.actions
    if led is None:
        return {
            "status": "NOT_PINNED",
            "reason": "no corporate-action ledger pinned: price windows are NOT checked for "
            "splits/bonuses and raw-price artifacts are possible",
        }
    anchor = api.panel.date_at(max(0, api.pos - 252))  # the longest look-back (252 rows)
    per_symbol = {
        s: [
            {"ex_date": a.ex_date.isoformat(), "price_ratio": a.price_ratio, "confidence": a.confidence}
            for a in api.actions_spanning(s, anchor)
        ]
        for s in symbols
    }
    return {
        "status": "AVAILABLE",
        "ledger_version": led.version,
        "ledger_digest": led.digest,
        "source_snapshot_id": led.source_snapshot_id,
        "detector": "ca_detect/1 (detected from the price data; no authoritative actions feed)",
        "per_symbol_actions_in_252_row_window": per_symbol,
        "treatment": "metrics whose look-back spans an action are omitted, never adjusted; "
        "each omission is declared in that symbol's corp_action evidence",
    }


def build_information_set(
    cfg: ResearchRunConfig,
    api: ResearchDataAPI,
    data: ResearchData,
    calendar: SessionCalendar,
    staleness: int,
    symbols: list[str],
    mode: ModeSpec,
) -> dict[str, Any]:
    pinned = cfg.data_source is not None
    return {
        "decision_date": api.decision_date.isoformat(),
        "information_cutoff": api.cutoff.isoformat(),
        "universe": symbols,
        "price": {
            "status": "AVAILABLE_PIT_SAFE" if pinned else "AVAILABLE_UNPINNED",
            "dataset": cfg.data_source.dataset if pinned else None,
            "snapshot_id": data.snapshot_id,
            "staleness_sessions": staleness,
        },
        "calendar": {
            "status": "AVAILABLE",
            "calendar_version": calendar.version,
            "calendar_digest": calendar.digest,
        },
        "corporate_actions": _actions(api, symbols),
        "vix": _vix(api, data),
        "news": _news(api, symbols, mode),
        "fundamentals": {
            "status": "UNAVAILABLE",
            "reason": "no fundamentals source",
            "consumed_by_mode": "fundamental" in mode.analysts,
            "treatment": NEUTRAL_RULE,
            "substituted": False,
        },
        "sentiment": {
            "status": "UNAVAILABLE",
            "reason": "no sentiment source",
            "consumed_by_mode": "sentiment" in mode.analysts,
            "treatment": NEUTRAL_RULE,
            "substituted": False,
        },
        "analysts_not_run_in_mode": sorted(
            {"fundamental", "news", "sentiment"} - set(mode.analysts)
        ),
    }
