"""Corporate-action detection v2 (``ca_detect/2``) and its ledger format (``corporate_action_ledger/2``).

v1 (``qe/ai/tools/corporate_actions.py``, ``nse-ca-v1``) is unchanged and is still what every
consumer reads. This module only writes a NEW ledger version; nothing in the engine or in a
research config imports it. Switching a consumer to v2 is a separate operator decision.

Why v2 (evidence: docs/fmp/evidence/E12-S3-reconciliation.md and E12-S3-ledger-v2.md).
v1 snaps the one-day CLOSE ratio to a clean split ratio within 2.5%, so it misses a split whenever
the stock also moved that day (TATASTEEL 2022-07-28: close ratio 0.1046, 4.6% from 0.1). On NSE the
base price is adjusted before the open, so the OPEN carries the share-count change and the rest of
the session carries the stock's own move (TATASTEEL opened at 98.10 after a 959.40 close: 0.1023).

What v2 does, per (symbol, session) — NSE prices are primary, FMP only corroborates:

  * candidate: the raw close ratio OR the raw opening gap (open_t / close_{t-1}) is <= 0.75 or
    >= 1.35 (v1's thresholds); the market guard is v1's (cross-sectional median |close move| < 5%);
  * price snap: one of three NSE measures is within 2.5% (v1's tolerance) of a target —
      - ``open_gap_adj``: the opening gap divided by the cross-sectional median opening gap,
      - ``close``: the raw close ratio (v1's measure, so every v1 event is still examined),
      - ``close_adj``: the close ratio divided by the cross-sectional median close ratio;
    targets are v1's clean ratios plus, when FMP lists share-count rows for that instrument on
    that same date, those rows' factors (and their product). A target that only FMP supplies is
    entered only because the NSE price shows it within 2.5% (``snap_source`` = FMP_TERMS);
  * plausibility (a failed check moves the event to ``demoted`` with the reason, never silently):
      - tick size: the move that snapped is more than two Rs 0.05 ticks (UVSL 0.05 -> 0.10 is not
        a consolidation);
      - price band: the raw close is within 20% of the adjusted base (prev close x ratio, one tick of
        rounding slack) — NSE price bands cap a session at 20%;
      - opening basis: the open is nearer the new price basis than the old one
        (|log gap| >= |log(gap / ratio)|). A share-count adjustment applies from the open; a
        session that opened on the old basis and fell later (ZEEL 2024-01-23, IBULHSGFIN
        2020-03-19) is not one;
  * volume corroboration: v1's rule against the snapped ratio;
  * FMP corroboration: an FMP share-count row for the same instrument and date whose factor is
    within 2.5% of the snapped ratio, or same-day rows whose factors multiply to it;
  * confidence: HIGH when the price snap is corroborated by volume OR by FMP, otherwise MEDIUM;
  * FMP terms within the price band: when no measure snaps within 2.5% but FMP lists a same-day
    share-count row and an NSE measure of a candidate break is within 20% (the price band) of FMP's
    factor, the event is entered at FMP's factor with confidence MEDIUM and ``price_evidence``
    WITHIN_BAND_OF_FMP (small caps often open or close at a circuit limit of the adjusted base:
    AARTIDRUGS 2020-09-30 closed at 0.2625 = 0.25 x 1.05). NSE prices alone would not enter it, so it
    is never HIGH; the plausibility checks below still apply;
  * same-day split + bonus: when FMP lists two or more rows that multiply to the NSE ratio, one
    action per row; when FMP lists one row and the NSE ratio divided by it is itself a clean ratio,
    two actions — the FMP row (corroborated) and the remainder (``component`` RESIDUAL, MEDIUM,
    because no second source gives its terms). Without FMP rows there is no evidence to split a
    move, so it stays one action.

FMP rows the NSE prices do not show never become actions; they are returned separately
(``fmp_only``) with the reason. FMP data is RESEARCH_ONLY / SINGLE_SOURCE (ADR-045).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import asdict, dataclass, field
from datetime import date
import hashlib
import json
import math
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from qe.ai.tools.corporate_actions import (
    CANDIDATE_DOWN,
    CANDIDATE_UP,
    LEDGER_DIR,
    MARKET_MOVE_CAP,
    SNAP_TARGETS,
    SNAP_TOLERANCE,
    VOLUME_LOOKBACK,
    LedgerError,
)

SCHEMA_V2 = "corporate_action_ledger/2"
DETECTOR_VERSION_V2 = "ca_detect/2"
PRICE_BAND = 0.20
TICK = 0.05  # Rs; the band applies to a tick-rounded base price, so one tick of slack each way
TICK_ARTEFACT = (
    0.10  # a move of at most two ticks is a tick-size artefact, not a share-count change
)
NEAR_DAYS = 5
MEASURES = ("open_gap_adj", "close", "close_adj")


@dataclass(frozen=True)
class FmpRow:
    """One curated FMP share-count row, already resolved to the NSE symbol used in the lake."""

    ex_date: date
    factor: float  # price factor, new price / old price
    action_type: str  # SPLIT_OR_BONUS | CONSOLIDATION
    terms: str = ""  # e.g. "10:1"; for the record only

    def describe(self) -> str:
        return f"{self.action_type} {self.terms + ', ' if self.terms else ''}factor {self.factor:.6g} on {self.ex_date}"


@dataclass(frozen=True)
class ActionV2:
    symbol: str
    ex_date: date
    kind: str  # SPLIT_OR_BONUS | CONSOLIDATION
    confidence: str  # HIGH | MEDIUM
    snapped_ratio: float  # the ratio this action applies (for a component: that component's)
    price_ratio: float  # raw close_t / close_{t-1}
    market_adjusted_ratio: float | None
    open_gap_ratio: float | None  # open_t / close_{t-1}
    market_adjusted_gap: float | None
    snap_measure: str  # which NSE measure snapped (MEASURES)
    snap_deviation: float  # |measure / target - 1| for the whole-day target
    snap_source: str  # CLEAN | FMP_TERMS
    prev_close: float
    open: float | None
    close: float
    volume_ratio: float | None
    volume_corroborated: bool
    fmp_corroborated: bool
    fmp_rows: tuple[str, ...] = ()
    component: str | None = None  # None | FMP_ROW | RESIDUAL (same-day decomposition)
    day_ratio: float | None = None  # the whole-day target when the day was decomposed
    price_evidence: str = "STRICT"  # STRICT (an NSE measure within 2.5%) | WITHIN_BAND_OF_FMP
    market_median_move: float = 0.0
    notes: tuple[str, ...] = field(default_factory=tuple)

    def to_json(self) -> dict[str, Any]:
        d = asdict(self)
        d["ex_date"] = self.ex_date.isoformat()
        d["fmp_rows"] = list(self.fmp_rows)
        d["notes"] = list(self.notes)
        return d

    @classmethod
    def from_json(cls, d: Mapping[str, Any]) -> ActionV2:
        return cls(
            **{
                **d,
                "ex_date": date.fromisoformat(d["ex_date"]),
                "fmp_rows": tuple(d.get("fmp_rows") or ()),
                "notes": tuple(d.get("notes") or ()),
            }
        )


@dataclass(frozen=True)
class Demoted:
    """A price break that snaps to a share-count ratio but fails a plausibility check."""

    symbol: str
    ex_date: date
    snapped_ratio: float
    price_ratio: float
    open_gap_ratio: float | None
    prev_close: float
    open: float | None
    close: float
    reason: str

    def to_json(self) -> dict[str, Any]:
        d = asdict(self)
        d["ex_date"] = self.ex_date.isoformat()
        return d


@dataclass(frozen=True)
class FmpOnly:
    """An FMP share-count row that NSE prices do not confirm. Never an action."""

    symbol: str
    ex_date: date
    fmp: str
    reason: str
    detectable: bool  # the factor is outside 0.75..1.35 and NSE has prices on both sessions

    def to_json(self) -> dict[str, Any]:
        d = asdict(self)
        d["ex_date"] = self.ex_date.isoformat()
        return d


@dataclass
class DetectionV2:
    actions: list[ActionV2]
    demoted: list[Demoted]
    fmp_only: list[FmpOnly]


def _r(x: float | None, nd: int = 6) -> float | None:
    return None if x is None or not math.isfinite(x) else round(float(x), nd)


def _dev(x: float, t: float) -> float:
    return abs(x / t - 1.0)


def _clean(t: float) -> bool:
    return any(abs(t / c - 1.0) < 1e-9 for c in SNAP_TARGETS)


def _snap_clean(x: float) -> float | None:
    best = min(SNAP_TARGETS, key=lambda t: _dev(x, t))
    return best if _dev(x, best) <= SNAP_TOLERANCE else None


def _kind(ratio: float) -> str:
    return "SPLIT_OR_BONUS" if ratio < 1 else "CONSOLIDATION"


def detect_v2(
    open_: pd.DataFrame,
    close: pd.DataFrame,
    volume: pd.DataFrame,
    fmp: Mapping[str, Iterable[FmpRow]] | None = None,
) -> DetectionV2:
    """Candidate corporate actions in (dates x symbols) open/close/volume panels.

    ``fmp`` maps an NSE symbol (a column of ``close``) to its FMP share-count rows. Pass ``None``
    or ``{}`` for a detection that uses NSE prices and volume only."""
    fmp_by_sym: dict[str, list[FmpRow]] = {s: list(rows) for s, rows in (fmp or {}).items()}
    open_ = open_.reindex(index=close.index, columns=close.columns)
    prev = close.shift(1)
    ratio = close / prev
    gap = open_.where(open_ > 0) / prev
    market_ratio = ratio.median(axis=1)
    market_gap = gap.median(axis=1)
    market_abs = ratio.sub(1.0).abs().median(axis=1)  # v1's idiosyncratic-move guard
    ratio_adj = ratio.div(market_ratio, axis=0)
    gap_adj = gap.div(market_gap, axis=0)
    index_dates = [pd.Timestamp(t).date() for t in close.index]

    cand = (
        (ratio <= CANDIDATE_DOWN)
        | (ratio >= CANDIDATE_UP)
        | (gap <= CANDIDATE_DOWN)
        | (gap >= CANDIDATE_UP)
    )
    actions: list[ActionV2] = []
    demoted: list[Demoted] = []
    used: set[tuple[str, date, float]] = set()

    for sym in close.columns[cand.any(axis=0)]:
        for i in np.flatnonzero(cand[sym].to_numpy()):
            if float(market_abs.iloc[i]) >= MARKET_MOVE_CAP:
                continue
            d = index_dates[i]
            r = float(ratio[sym].iloc[i])
            if not math.isfinite(r):
                continue
            g = float(gap[sym].iloc[i])
            m = {
                "open_gap_adj": float(gap_adj[sym].iloc[i]),
                "close": r,
                "close_adj": float(ratio_adj[sym].iloc[i]),
            }
            today = [f for f in fmp_by_sym.get(str(sym), []) if f.ex_date == d]
            targets = list(SNAP_TARGETS) + [f.factor for f in today]
            if len(today) > 1:
                targets.append(math.prod(f.factor for f in today))
            best: tuple[float, str, float] | None = None  # (deviation, measure, target)
            for name in MEASURES:
                x = m[name]
                if not math.isfinite(x):
                    continue
                for t in targets:
                    dv = _dev(x, t)
                    if dv <= SNAP_TOLERANCE and (best is None or dv < best[0] - 1e-12):
                        best = (dv, name, t)
            evidence = "STRICT"
            if best is None and today:  # FMP's terms within the price band of an NSE break
                fmp_targets = [f.factor for f in today] + (
                    [math.prod(f.factor for f in today)] if len(today) > 1 else []
                )
                for name in MEASURES:
                    x = m[name]
                    for t in fmp_targets if math.isfinite(x) else ():
                        dv = _dev(x, t)
                        if dv <= PRICE_BAND and (best is None or dv < best[0] - 1e-12):
                            best = (dv, name, t)
                evidence = "WITHIN_BAND_OF_FMP"
            if best is None:
                continue
            dev, measure, t = best
            p_close = float(prev[sym].iloc[i])
            c_close = float(close[sym].iloc[i])
            o_val = float(open_[sym].iloc[i]) if math.isfinite(g) else None

            reason = None
            base_px = p_close * t
            moved = abs((o_val if measure == "open_gap_adj" else c_close) - p_close)
            if moved <= TICK_ARTEFACT + 1e-9:
                reason = (
                    f"tick-size artefact: the {'open' if measure == 'open_gap_adj' else 'close'} moved "
                    f"{moved:.2f} from {p_close:g}, at most two Rs 0.05 ticks; at this price level a tick is a "
                    "5-100% ratio and cannot identify a share-count change"
                )
            elif not (
                (base_px - TICK) * (1 - PRICE_BAND) * (1 - 1e-6)
                <= c_close
                <= (base_px + TICK) * (1 + PRICE_BAND) * (1 + 1e-6)
            ):
                reason = (
                    f"close {c_close:g} is {_dev(r, t):.1%} from the adjusted base {base_px:.4g} "
                    f"(prev close {p_close:g} x {t:.6g}); NSE price bands cap a session at 20% of the base"
                )
            elif math.isfinite(g) and abs(math.log(g)) < abs(math.log(g / t)):
                reason = (
                    f"opened on the old price basis: open {o_val:g} vs prev close {p_close:g} (gap {g:.4g}) "
                    f"is nearer 1 than the ratio {t:.6g}; a share-count adjustment applies from the open"
                )
            if reason:
                demoted.append(
                    Demoted(
                        str(sym),
                        d,
                        _r(t),
                        _r(r),
                        _r(g),
                        round(p_close, 4),
                        None if o_val is None else round(o_val, 4),
                        round(c_close, 4),
                        reason,
                    )
                )
                continue

            vol = volume[sym]
            prior = vol.iloc[max(0, i - VOLUME_LOOKBACK) : i].dropna()
            vr = (
                float(vol.iloc[i] / prior.median())
                if len(prior) >= 5 and prior.median() > 0
                else None
            )

            def vol_ok(target: float, vr: float | None = vr) -> bool:
                shares_change = 1.0 / target
                if shares_change > 1:
                    return vr is not None and vr >= 0.7 * shares_change
                return vr is not None and vr <= 2.0 * shares_change

            notes: list[str] = []
            if not math.isfinite(g):
                notes.append("no usable open price: the opening-basis check could not run")
            single = [f for f in today if _dev(f.factor, t) <= SNAP_TOLERANCE]
            combined = (
                len(today) > 1 and _dev(math.prod(f.factor for f in today), t) <= SNAP_TOLERANCE
            )
            base = {
                "symbol": str(sym),
                "ex_date": d,
                "price_ratio": _r(r),
                "market_adjusted_ratio": _r(m["close_adj"]),
                "open_gap_ratio": _r(g),
                "market_adjusted_gap": _r(m["open_gap_adj"]),
                "snap_measure": measure,
                "snap_deviation": round(dev, 5),
                "prev_close": round(p_close, 4),
                "open": None if o_val is None else round(o_val, 4),
                "close": round(c_close, 4),
                "volume_ratio": None if vr is None else round(vr, 3),
                "market_median_move": round(float(market_abs.iloc[i]), 5),
            }
            source = "CLEAN" if _clean(t) else "FMP_TERMS"
            if source == "FMP_TERMS" and evidence == "STRICT":
                notes.append(
                    "the ratio is FMP's terms, which the NSE price matches within 2.5%; it is not one of v1's clean ratios"
                )

            if evidence == "WITHIN_BAND_OF_FMP":  # never HIGH: NSE prices alone would not enter it
                rows = [f for f in today if abs(f.factor - t) < 1e-12] or today
                note = (
                    f"admitted on FMP's terms: the NSE {measure} measure is {dev:.1%} from FMP's factor, inside the "
                    "20% price band but not within 2.5% of any ratio (often a circuit-limit open or close); "
                    "MEDIUM because NSE prices alone would not have entered it"
                )
                for f in rows:
                    used.add((str(sym), d, f.factor))
                    actions.append(
                        ActionV2(
                            **base,
                            kind=_kind(f.factor),
                            snapped_ratio=_r(f.factor),
                            snap_source="CLEAN" if _clean(f.factor) else "FMP_TERMS",
                            confidence="MEDIUM",
                            volume_corroborated=vol_ok(t),
                            fmp_corroborated=True,
                            fmp_rows=tuple(x.describe() for x in rows),
                            component="FMP_ROW" if len(rows) > 1 else None,
                            day_ratio=_r(t) if len(rows) > 1 else None,
                            price_evidence="WITHIN_BAND_OF_FMP",
                            notes=(*notes, note),
                        )
                    )
            elif single:  # FMP corroborates the whole move
                f = single[0]
                used.add((str(sym), d, f.factor))
                actions.append(
                    ActionV2(
                        **base,
                        kind=_kind(t),
                        snapped_ratio=_r(t),
                        snap_source=source,
                        confidence="HIGH",
                        volume_corroborated=vol_ok(t),
                        fmp_corroborated=True,
                        fmp_rows=(f.describe(),),
                        notes=tuple(notes),
                    )
                )
            elif combined:  # FMP lists every same-day component
                for f in today:
                    used.add((str(sym), d, f.factor))
                    actions.append(
                        ActionV2(
                            **base,
                            kind=_kind(f.factor),
                            snapped_ratio=_r(f.factor),
                            snap_source=source,
                            confidence="HIGH",
                            volume_corroborated=vol_ok(t),
                            fmp_corroborated=True,
                            fmp_rows=tuple(x.describe() for x in today),
                            component="FMP_ROW",
                            day_ratio=_r(t),
                            notes=(
                                *notes,
                                f"one of {len(today)} same-day FMP rows whose factors "
                                f"multiply to the NSE ratio {t:.6g}",
                            ),
                        )
                    )
            elif len(today) == 1 and (rest := _snap_clean(t / today[0].factor)) is not None:
                f = today[0]
                used.add((str(sym), d, f.factor))
                actions.append(
                    ActionV2(
                        **base,
                        kind=_kind(f.factor),
                        snapped_ratio=_r(f.factor),
                        snap_source=source,
                        confidence="HIGH",
                        volume_corroborated=vol_ok(t),
                        fmp_corroborated=True,
                        fmp_rows=(f.describe(),),
                        component="FMP_ROW",
                        day_ratio=_r(t),
                        notes=(
                            *notes,
                            f"the NSE ratio {t:.6g} is this FMP row x a remainder of "
                            f"{rest:.6g} on the same day",
                        ),
                    )
                )
                actions.append(
                    ActionV2(
                        **base,
                        kind=_kind(rest),
                        snapped_ratio=_r(rest),
                        snap_source="CLEAN",
                        confidence="MEDIUM",
                        volume_corroborated=vol_ok(t),
                        fmp_corroborated=False,
                        fmp_rows=(),
                        component="RESIDUAL",
                        day_ratio=_r(t),
                        notes=(
                            *notes,
                            f"remainder of the NSE ratio {t:.6g} after FMP's {f.describe()}; "
                            "a clean ratio, but no second source gives its terms",
                        ),
                    )
                )
            else:
                if today:
                    notes.append(
                        "FMP lists " + "; ".join(x.describe() for x in today) + " the same day, "
                        "which does not explain this ratio"
                    )
                actions.append(
                    ActionV2(
                        **base,
                        kind=_kind(t),
                        snapped_ratio=_r(t),
                        snap_source=source,
                        confidence="HIGH" if vol_ok(t) else "MEDIUM",
                        volume_corroborated=vol_ok(t),
                        fmp_corroborated=False,
                        notes=tuple(notes),
                    )
                )

    actions.sort(key=lambda a: (a.ex_date, a.symbol, a.component or "", a.snapped_ratio))
    demoted.sort(key=lambda x: (x.ex_date, x.symbol))
    fmp_only = _fmp_only(fmp_by_sym, used, actions, demoted, close, ratio, gap, gap_adj, market_abs)
    return DetectionV2(actions, demoted, fmp_only)


def _fmp_only(
    fmp_by_sym, used, actions, demoted, close, ratio, gap, gap_adj, market_abs
) -> list[FmpOnly]:
    pos = {pd.Timestamp(t).date(): i for i, t in enumerate(close.index)}
    start, end = (
        (pd.Timestamp(close.index[0]).date(), pd.Timestamp(close.index[-1]).date())
        if len(close.index)
        else (None, None)
    )
    by_sym: dict[str, list[ActionV2]] = {}
    for a in actions:
        by_sym.setdefault(a.symbol, []).append(a)
    dem = {(x.symbol, x.ex_date): x for x in demoted}
    out: list[FmpOnly] = []
    for sym, rows in fmp_by_sym.items():
        for f in rows:
            if (
                start is None
                or not (start < f.ex_date <= end)
                or (sym, f.ex_date, f.factor) in used
            ):
                continue
            i = pos.get(f.ex_date)
            in_band = CANDIDATE_DOWN < f.factor < CANDIDATE_UP
            r = (
                float(ratio[sym].iloc[i])
                if i is not None and sym in ratio.columns
                else float("nan")
            )
            if not math.isfinite(r):
                reason = "no NSE close on the ex-date or on the session before it in the lake (a gap in our data)"
                out.append(FmpOnly(sym, f.ex_date, f.describe(), reason, False))
                continue
            g = float(gap[sym].iloc[i])
            ga = float(gap_adj[sym].iloc[i])
            seen = f"NSE close ratio {r:.4g}, opening gap {g:.4g} (market-adjusted {ga:.4g})"
            near = [
                a
                for a in by_sym.get(sym, [])
                if a.ex_date != f.ex_date
                and abs((a.ex_date - f.ex_date).days) <= NEAR_DAYS
                and _dev(a.snapped_ratio, f.factor) <= SNAP_TOLERANCE
            ]
            same = [a for a in by_sym.get(sym, []) if a.ex_date == f.ex_date]
            if in_band:
                reason = f"factor {f.factor:.4g} is between {CANDIDATE_DOWN} and {CANDIDATE_UP}: below the detection threshold; {seen}"
            elif float(market_abs.iloc[i]) >= MARKET_MOVE_CAP:
                reason = f"market-wide move that day (median |move| {float(market_abs.iloc[i]):.1%}); {seen}"
            elif (sym, f.ex_date) in dem:
                reason = f"the NSE break was demoted: {dem[(sym, f.ex_date)].reason}"
            elif near:
                reason = f"NSE prices show this factor on {near[0].ex_date} instead (date disagreement); {seen}"
            elif same:
                reason = (
                    f"NSE shows a break that day at ratio {same[0].day_ratio or same[0].snapped_ratio:g}, "
                    f"which this factor does not explain; {seen}"
                )
            else:
                reason = f"NSE prices show no break within 2.5% of any ratio nor within the 20% price band of this factor: {seen}"
            out.append(FmpOnly(sym, f.ex_date, f.describe(), reason, not in_band))
    return sorted(out, key=lambda x: (x.ex_date, x.symbol, x.fmp))


# ── the ledger file ──────────────────────────────────────────────────────────
def _digest(doc: Mapping[str, Any]) -> str:
    body = {k: v for k, v in doc.items() if k != "digest"}
    return hashlib.sha256(
        json.dumps(body, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def build_ledger_doc(
    version: str,
    source_snapshot_id: str,
    result: DetectionV2,
    *,
    header: Mapping[str, Any],
    provenance: Mapping[str, Any],
    summary: Mapping[str, Any],
    changes_vs_previous: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """The v2 ledger document. Entries keep v1's core fields (symbol, ex_date, kind, confidence,
    snapped_ratio, price_ratio, prev_close, close, volume_ratio, market_median_move), so readers of
    those fields work unchanged; each entry adds its evidence."""
    doc: dict[str, Any] = {
        "schema": SCHEMA_V2,
        "version": version,
        "source_snapshot_id": source_snapshot_id,
        "detector": DETECTOR_VERSION_V2,
        "header": dict(header),
        "provenance": dict(provenance),
        "summary": dict(summary),
        "changes_vs_previous": dict(changes_vs_previous or {}),
        "entries": [a.to_json() for a in result.actions],
        "demoted": [x.to_json() for x in result.demoted],
        "fmp_only_not_confirmed_by_nse_prices": [x.to_json() for x in result.fmp_only],
    }
    doc["digest"] = _digest(doc)
    return doc


def ledger_path_v2(version: str, base_dir: str | Path = ".") -> Path:
    return Path(base_dir) / LEDGER_DIR / f"nse-ca-{version}.json"


def save_ledger_doc(doc: Mapping[str, Any], path: str | Path) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "x", encoding="utf-8") as fh:  # a version is written once
        fh.write(json.dumps(doc, indent=1, sort_keys=True) + "\n")
    return path


def read_ledger_v2(path: str | Path) -> dict[str, Any]:
    """Read a v2 ledger and check its digest. Returns the document."""
    doc = json.loads(Path(path).read_text(encoding="utf-8"))
    if doc.get("schema") != SCHEMA_V2:
        raise LedgerError(f"unsupported ledger schema {doc.get('schema')!r}")
    if _digest(doc) != doc.get("digest"):
        raise LedgerError(
            f"corporate-action ledger {doc.get('version')} digest mismatch — the file was edited"
        )
    for e in doc["entries"]:
        ActionV2.from_json(e)  # every entry parses
    return doc
