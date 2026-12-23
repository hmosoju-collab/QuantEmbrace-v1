"""NSE results-announcement dates, and the join that makes Indian statement rows ``ANNOUNCED`` (story E11-S4).

Indian statements from FMP carry no publication date (docs/fmp/05 §5). NSE's corporate
announcements do: when a board approves quarterly or annual results, the company files an
"Outcome of Board Meeting" (or an "Integrated Filing- Financial") whose text names the period,
e.g. "has submitted to the Exchange, the financial results for the period ended September 30,
2026". This module reads the raw announcement batches written by
``scripts/backtest/download_nse_announcements.py`` (``backtest-data/raw/nse_announcements/
ingest=*/announcements.jsonl``) and keeps, per (NSE symbol, period end), the EARLIEST such
announcement date.

Rules:
    * A record counts only when its NSE category (``desc``) is one of RESULT_CATEGORIES, its text
      mentions financial results, it is not a delay / non-submission notice, and the text names a
      period end that is the last day of a month ("ended September 30, 2026", "ended 30th
      September, 2026", "ended 30.09.2026", …). Anything else is ignored (and counted).
    * The announcement time is the later of ``an_dt`` and ``exchdisstime`` (IST), the same rule as
      the AI corpus (``qe.ai.corpus.ingest``); only its date is used.
    * The earliest qualifying announcement per (symbol, period end) wins. A later mention of the
      same period (a press release, a newspaper copy, a revision) can only make the date later,
      which is never a look-ahead; a missing early announcement (a gap in our downloads) likewise
      only makes it later.
    * The join (``fundamentals_loader``) upgrades an NSE row whose quality is FIRST_SEEN, ESTIMATED
      or NONE to ANNOUNCED with ``available_at`` = open of the first NSE session after the
      announcement date, by ``pit.derive_available_at`` — which refuses an announcement on or before
      the period end or after our own retrieval of the row (the row then keeps its quality). The
      quarter Q4 row and the FY row share a period end and therefore one announcement.

``AnnouncementDates.source`` is a hash of the input batch files' contents, recorded by the
loader in its provenance so a study names the exact announcement data it used.

Standard library only. Files are read only; ``require_local`` stops before an evicted file.
"""

from __future__ import annotations

import calendar
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
import hashlib
import json
from pathlib import Path
import re
from typing import Any

from backtesting.eviction import require_local

RESULT_CATEGORIES = ("Outcome of Board Meeting", "Integrated Filing- Financial", "Financial Result Updates")
_EXCLUDE = re.compile(r"non[- ]?submission|delay", re.IGNORECASE)
_MENTIONS = re.compile(r"financial\s+results?", re.IGNORECASE)
_MONTHS = {name.lower(): i for i, name in enumerate(calendar.month_name) if name}
_MONTHS.update({name.lower(): i for i, name in enumerate(calendar.month_abbr) if name})
_MONTHS["sept"] = 9
_MONTH = r"([A-Za-z]{3,9})\.?"
_DAY = r"(\d{1,2})(?:st|nd|rd|th|ST|ND|RD|TH|Th)?"
_ENDED = r"ended\s*(?:on\s*)?(?:the\s*)?"
_PATTERNS = (
    re.compile(_ENDED + _MONTH + r"\s*" + _DAY + r"\s*,?\s*(\d{4})", re.IGNORECASE),   # September 30, 2026
    re.compile(_ENDED + _DAY + r"\s*" + _MONTH + r"\s*,?\s*(\d{4})", re.IGNORECASE),   # 30th September, 2026
    re.compile(_ENDED + r"(\d{1,2})[./-](\d{1,2})[./-](\d{4})", re.IGNORECASE),        # 30.09.2026
)
_TIME_FORMATS = ("%d-%b-%Y %H:%M:%S", "%d-%b-%Y %H:%M", "%Y-%m-%d %H:%M:%S")


def _month_end(year: int, month: int, day: int) -> date | None:
    if not 1 <= month <= 12:
        return None
    last = calendar.monthrange(year, month)[1]
    return date(year, month, day) if day == last else None


def period_end_in(text: str) -> date | None:
    """The first month-end date named as "ended <date>" in ``text``, or None."""
    for number, pattern in enumerate(_PATTERNS):
        for match in pattern.finditer(text):
            try:
                if number == 0:
                    month, day, year = _MONTHS.get(match.group(1).lower()), int(match.group(2)), int(match.group(3))
                elif number == 1:
                    day, month, year = int(match.group(1)), _MONTHS.get(match.group(2).lower()), int(match.group(3))
                else:
                    day, month, year = int(match.group(1)), int(match.group(2)), int(match.group(3))
            except (TypeError, ValueError):
                continue
            if month is None:
                continue
            found = _month_end(year, month, day)
            if found is not None:
                return found
    return None


def _when(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    for fmt in _TIME_FORMATS:
        try:
            return datetime.strptime(value.strip(), fmt)
        except ValueError:
            continue
    return None


def parse_results_announcement(record: Mapping[str, Any]) -> tuple[str, date, date] | None:
    """(NSE symbol, period end, announcement date in IST) for a results announcement, else None."""
    if record.get("desc") not in RESULT_CATEGORIES:
        return None
    text = str(record.get("attchmntText") or "")
    if not _MENTIONS.search(text) or _EXCLUDE.search(text):
        return None
    symbol = str(record.get("symbol") or "").strip().upper()
    period_end = period_end_in(text)
    times = [t for t in (_when(record.get("an_dt")), _when(record.get("exchdisstime"))) if t is not None]
    if not symbol or period_end is None or not times:
        return None
    return symbol, period_end, max(times).date()  # the later time: when it was surely public


@dataclass(frozen=True)
class AnnouncementDates:
    """Earliest results announcement per (NSE symbol, period end)."""

    by_key: Mapping[tuple[str, date], date]
    source: str  # "nse-ann:<sha256 of the input files>"
    stats: Mapping[str, int] = field(default_factory=dict)

    def lookup(self, symbol: str, period_end: date) -> date | None:
        return self.by_key.get((symbol.upper(), period_end))

    def __len__(self) -> int:
        return len(self.by_key)


def from_records(records: Iterable[Mapping[str, Any]], *, source: str) -> AnnouncementDates:
    best: dict[tuple[str, date], date] = {}
    stats: Counter = Counter()
    for record in records:
        stats["records"] += 1
        parsed = parse_results_announcement(record)
        if parsed is None:
            stats["not_a_results_announcement"] += 1
            continue
        symbol, period_end, announced = parsed
        if announced <= period_end:
            stats["announced_on_or_before_period_end"] += 1
            continue
        stats["results_announcements"] += 1
        key = (symbol, period_end)
        if key not in best or announced < best[key]:
            best[key] = announced
    stats["keys"] = len(best)
    return AnnouncementDates(best, source, dict(stats))


def from_raw_batches(paths: Iterable[Path]) -> AnnouncementDates:
    """Read raw announcement batches (one wrapper per line: ``{"record": {...}, ...}``)."""
    files = sorted(Path(p) for p in paths)
    if not files:
        raise FileNotFoundError("no announcement batch given")
    require_local(files, root=files[0].parent.parent, download_flag="--hydrate")
    digest = hashlib.sha256()

    def records() -> Iterable[Mapping[str, Any]]:
        for path in files:
            with open(path, "rb") as fh:
                for line in fh:
                    digest.update(line)
                    if not line.strip():
                        continue
                    try:
                        wrapper = json.loads(line)
                    except ValueError:
                        continue
                    record = wrapper.get("record") if isinstance(wrapper, dict) else None
                    if isinstance(record, dict):
                        yield record

    built = from_records(records(), source="")
    return AnnouncementDates(built.by_key, f"nse-ann:{digest.hexdigest()[:16]}", built.stats)


def raw_batches(data_root: Path) -> list[Path]:
    """Every raw batch under ``<data_root>/raw/nse_announcements``."""
    return sorted((Path(data_root) / "raw" / "nse_announcements").glob("ingest=*/announcements.jsonl"))
