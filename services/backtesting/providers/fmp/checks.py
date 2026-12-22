"""FMP dataset checks run by ``validate`` on top of the built-in ones (story E09-S5).

Each entry is a factory taking the dataset's catalog spec and returning a streaming
check (``validate.Check``). Kept deliberately few: these catch a response that is
internally impossible. They do not judge whether FMP's values are right — that is what
the cross-checks against the primary sources are for (docs/fmp/05, docs/fmp/06).
"""

from __future__ import annotations

from collections.abc import Callable
import math
from typing import Any

from backtesting.providers.catalog import DatasetSpec
from backtesting.providers.validate import ERROR, WARN, Check, Finding, LandedResponse

_MAX_EXAMPLES = 5


def _number(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


class OhlcSanity:
    """Daily bars: prices positive, high >= low, volume not negative (ERROR);
    open or close outside the day's range (WARN — the probe saw rounding do this)."""

    name = "ohlc_sanity"

    def __init__(self, open_: str, high: str, low: str, close: str, volume: str):
        self._fields = (open_, high, low, close, volume)
        self._impossible = self._outside = 0
        self._examples: list[str] = []

    def feed(self, resp: LandedResponse) -> None:
        o_name, h_name, l_name, c_name, v_name = self._fields
        for row in resp.records:
            o, h, l, c = (_number(row.get(n)) for n in (o_name, h_name, l_name, c_name))  # noqa: E741
            v = _number(row.get(v_name))
            if None in (o, h, l, c):
                continue  # absence and unparseable values are reported by the schema checks
            if min(o, h, l, c) <= 0 or h < l or (v is not None and v < 0):
                self._impossible += 1
                if len(self._examples) < _MAX_EXAMPLES:
                    self._examples.append(f"{row.get('symbol')} {row.get('date')}: o={o} h={h} l={l} c={c} v={v}")
            elif max(o, c) > h or min(o, c) < l:
                self._outside += 1

    def finish(self) -> list[Finding]:
        out = []
        if self._impossible:
            out.append(Finding(self.name, ERROR, "bar with a non-positive price, high below low, or negative volume",
                               self._impossible, tuple(self._examples)))
        if self._outside:
            out.append(Finding(self.name, WARN, "bar whose open or close lies outside its high-low range",
                               self._outside))
        return out


class SplitRatio:
    name = "split_ratio"

    def __init__(self) -> None:
        self._count = 0
        self._examples: list[str] = []

    def feed(self, resp: LandedResponse) -> None:
        for row in resp.records:
            num, den = _number(row.get("numerator")), _number(row.get("denominator"))
            if num is None or den is None:
                continue
            if num <= 0 or den <= 0:
                self._count += 1
                if len(self._examples) < _MAX_EXAMPLES:
                    self._examples.append(f"{row.get('symbol')} {row.get('date')}: {num}:{den}")

    def finish(self) -> list[Finding]:
        if not self._count:
            return []
        return [Finding(self.name, ERROR, "split with a zero or negative ratio term", self._count,
                        tuple(self._examples))]


CheckFactory = Callable[[DatasetSpec], Check]
_ADJ = ("adjOpen", "adjHigh", "adjLow", "adjClose", "volume")

DATASET_CHECKS: dict[str, tuple[CheckFactory, ...]] = {
    "eod_full": (lambda _spec: OhlcSanity("open", "high", "low", "close", "volume"),),
    "eod_non_split_adjusted": (lambda _spec: OhlcSanity(*_ADJ),),
    "eod_dividend_adjusted": (lambda _spec: OhlcSanity(*_ADJ),),
    "splits": (lambda _spec: SplitRatio(),),
}
