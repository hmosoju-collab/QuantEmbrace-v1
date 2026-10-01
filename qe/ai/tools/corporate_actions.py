"""Corporate-action detection and a versioned ledger (flagging, never adjusting).

The price lakes hold raw Bhavcopy closes, so a split or bonus shows up as a one-day
crash (KOTAKBANK -80% on 2026-01-14) and silently corrupts every return, drawdown and
moving-average window that spans it. This module DETECTS such events from the data
itself and records them in an immutable, digest-checked ledger. Research tools then
omit — never adjust — the metrics whose look-back spans an event, and say so.

Detection (conservative by design: a false positive only omits a metric):
  * one-day close ratio r = close_t / close_{t-1} on consecutive rows of one symbol;
  * a candidate is r <= 0.75 or r >= 1.35 AND r snaps (within 2.5%) to a clean
    split/bonus/consolidation ratio (1/2, 1/3, 2/3, 1/4, 1/5, 1/6, 1/8, 1/10, 1/20 and
    their inverses);
  * the move must be idiosyncratic: the cross-sectional median |move| that day < 5%;
  * confidence HIGH when traded volume corroborates (volume_t / median volume of the
    prior 20 rows is at least 70% of the share-count change), otherwise MEDIUM.
There is no authoritative corporate-actions feed in the repository; the ledger says so.
"""

from collections.abc import Iterable
from dataclasses import asdict, dataclass
from datetime import date
import hashlib
import json
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

SCHEMA = "corporate_action_ledger/1"
LEDGER_DIR = Path("governance") / "corporate_actions"
DETECTOR_VERSION = "ca_detect/1"

CANDIDATE_DOWN, CANDIDATE_UP = 0.75, 1.35
SNAP_TOLERANCE = 0.025
MARKET_MOVE_CAP = 0.05
VOLUME_LOOKBACK = 20
CLEAN_RATIOS = (1 / 2, 1 / 3, 2 / 3, 1 / 4, 1 / 5, 1 / 6, 1 / 8, 1 / 10, 1 / 20)
SNAP_TARGETS = tuple(sorted({*CLEAN_RATIOS, *(1 / r for r in CLEAN_RATIOS)}))


class LedgerError(RuntimeError):
    pass


@dataclass(frozen=True)
class CorporateAction:
    symbol: str
    ex_date: date  # first session that trades on the new price basis
    price_ratio: float  # close_t / close_{t-1}
    snapped_ratio: float  # the clean ratio it matches
    kind: str  # SPLIT_OR_BONUS | CONSOLIDATION
    confidence: str  # HIGH | MEDIUM
    prev_close: float
    close: float
    volume_ratio: float | None  # volume_t / median(volume of the prior 20 rows)
    market_median_move: float

    def to_json(self) -> dict[str, Any]:
        d = asdict(self)
        d["ex_date"] = self.ex_date.isoformat()
        return d

    @classmethod
    def from_json(cls, d: dict[str, Any]) -> "CorporateAction":
        return cls(**{**d, "ex_date": date.fromisoformat(d["ex_date"])})


def _snap(r: float) -> float | None:
    best = min(SNAP_TARGETS, key=lambda t: abs(r / t - 1.0))
    return best if abs(r / best - 1.0) <= SNAP_TOLERANCE else None


def detect(close: pd.DataFrame, volume: pd.DataFrame) -> list[CorporateAction]:
    """Candidate corporate actions in a (dates x symbols) close/volume panel."""
    ratio = close / close.shift(1)  # consecutive panel rows; NaN where either side is missing
    market = ratio.sub(1.0).abs().median(axis=1)  # idiosyncratic-move guard
    out: list[CorporateAction] = []
    cand = (ratio <= CANDIDATE_DOWN) | (ratio >= CANDIDATE_UP)
    for sym in close.columns[cand.any(axis=0)]:
        r_col = ratio[sym]
        rows = np.flatnonzero(cand[sym].to_numpy())
        for i in rows:
            r = float(r_col.iloc[i])
            snapped = _snap(r)
            if snapped is None or float(market.iloc[i]) >= MARKET_MOVE_CAP:
                continue
            vol = volume[sym]
            prior = vol.iloc[max(0, i - VOLUME_LOOKBACK) : i].dropna()
            vr = float(vol.iloc[i] / prior.median()) if len(prior) >= 5 and prior.median() > 0 else None
            shares_change = 1.0 / snapped  # a 1:5 split multiplies the share count by 5
            if shares_change > 1:  # split / bonus: traded volume should jump
                corroborated = vr is not None and vr >= 0.7 * shares_change
            else:  # consolidation: traded volume should fall
                corroborated = vr is not None and vr <= 2.0 * shares_change
            out.append(
                CorporateAction(
                    symbol=str(sym),
                    ex_date=pd.Timestamp(close.index[i]).date(),
                    price_ratio=round(r, 6),
                    snapped_ratio=round(snapped, 6),
                    kind="SPLIT_OR_BONUS" if r < 1 else "CONSOLIDATION",
                    confidence="HIGH" if corroborated else "MEDIUM",
                    prev_close=round(float(close[sym].iloc[i - 1]), 4),
                    close=round(float(close[sym].iloc[i]), 4),
                    volume_ratio=None if vr is None else round(vr, 3),
                    market_median_move=round(float(market.iloc[i]), 5),
                )
            )
    return sorted(out, key=lambda a: (a.ex_date, a.symbol))


def ledger_digest(version: str, source_snapshot_id: str, entries: Iterable[CorporateAction]) -> str:
    payload = {
        "version": version,
        "source_snapshot_id": source_snapshot_id,
        "detector": DETECTOR_VERSION,
        "entries": [e.to_json() for e in sorted(entries, key=lambda a: (a.ex_date, a.symbol))],
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


class CorporateActionLedger:
    def __init__(
        self,
        version: str,
        source_snapshot_id: str,
        entries: Iterable[CorporateAction],
        provenance: dict[str, Any] | None = None,
    ):
        self.version = version
        self.source_snapshot_id = source_snapshot_id
        self.entries = sorted(entries, key=lambda a: (a.ex_date, a.symbol))
        self.provenance = dict(provenance or {})
        self.digest = ledger_digest(version, source_snapshot_id, self.entries)
        self._by_symbol: dict[str, list[CorporateAction]] = {}
        for e in self.entries:
            self._by_symbol.setdefault(e.symbol, []).append(e)

    def for_symbol(self, symbol: str) -> list[CorporateAction]:
        return list(self._by_symbol.get(symbol, ()))

    def spanning(self, symbol: str, anchor: date, through: date) -> list[CorporateAction]:
        """Actions whose ex_date is after ``anchor`` and on/before ``through``: a look-back
        that starts at ``anchor`` and ends at ``through`` crosses each of them."""
        return [e for e in self._by_symbol.get(symbol, ()) if anchor < e.ex_date <= through]

    def to_json(self) -> dict[str, Any]:
        return {
            "schema": SCHEMA,
            "version": self.version,
            "source_snapshot_id": self.source_snapshot_id,
            "detector": DETECTOR_VERSION,
            "provenance": self.provenance,
            "digest": self.digest,
            "entries": [e.to_json() for e in self.entries],
        }

    @classmethod
    def from_json(cls, raw: dict[str, Any]) -> "CorporateActionLedger":
        if raw.get("schema") != SCHEMA:
            raise LedgerError(f"unsupported ledger schema {raw.get('schema')!r}")
        led = cls(
            raw["version"],
            raw["source_snapshot_id"],
            [CorporateAction.from_json(e) for e in raw["entries"]],
            raw.get("provenance"),
        )
        if led.digest != raw.get("digest"):
            raise LedgerError(
                f"corporate-action ledger {led.version} digest mismatch "
                f"(file says {raw.get('digest')}, content is {led.digest}) — the file was edited"
            )
        return led


def ledger_path(version: str, base_dir: str | Path = ".") -> Path:
    return Path(base_dir) / LEDGER_DIR / f"nse-ca-{version}.json"


def save_ledger(led: CorporateActionLedger, base_dir: str | Path = ".") -> Path:
    path = ledger_path(led.version, base_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "x", encoding="utf-8") as fh:  # a version is written once
        fh.write(json.dumps(led.to_json(), indent=1, sort_keys=True) + "\n")
    return path


def read_ledger(path: str | Path) -> CorporateActionLedger:
    return CorporateActionLedger.from_json(json.loads(Path(path).read_text(encoding="utf-8")))
