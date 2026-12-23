"""Point-in-time fundamentals for ``qe``, read only through pinned snapshots (story E16-S1).

A promoted fundamentals build (``lake/fundamentals/dataset=<d>/build=<id>/``) is ONE observation
of the provider's view, taken when its ingest was retrieved. This loader is given snapshot ids,
never directories; each snapshot pins one build (``qe.data.pinned_build``: manifest checked, every
file re-hashed, every read hash-checked again, fail closed on any mismatch).

    funds = Fundamentals(lake_root, ["ds-735185e8f9684fd0"])
    funds.as_of("US", "income", "quarter", "AAPL", date(2020, 3, 2))   # rows, oldest period first
    funds.as_of_instrument("US0378331005@NASDAQ", "US", "income", "annual", date(2020, 3, 2))
    funds.panel("revenue", dates, market="US", statement="income", freq="quarter", symbols=["AAPL"])
    funds.provenance()            # snapshot ids, builds, opt-ins and reasons, refusals by tier

Rules (the same as the research loader ``services/backtesting/fundamentals_loader.py``, which this
module must agree with and must not import; ``tests/qe/test_qe_fundamentals.py`` proves parity):

    * ``available_at`` and ``available_at_quality`` are the STORED values. No availability rule is
      recomputed here. The one rule applied at load is the revision floor below, as the research
      loader applies it.
    * Across several pinned builds, one build is one observation of each period. Per period (within
      one ``market/statement/freq/symbol`` file), observations are ordered by (first_seen_at, build
      id); an observation with the same ``values_hash`` as the one before it is dropped; the rest
      are revisions 0, 1, ... A revision after the first is usable only from the open of the first
      weekday strictly after the exchange-local date it was first seen; when that is later than its
      stored ``available_at`` it replaces it and the quality becomes FIRST_SEEN.
    * ``as_of`` serves, per period, the highest revision whose ``available_at`` is at or before the
      cutoff. A ``date`` cutoff means that date's session open (US 09:30 New York, NSE 09:15
      Kolkata); an aware ``datetime`` is used as given; a naive one is refused.
    * FILED, ANNOUNCED and FIRST_SEEN are served by default. When the version a query WOULD read is
      ESTIMATED (NONE rows have no ``available_at`` and are never readable), the load raises
      ``IneligibleData`` unless the caller opted in with ``FundamentalsOptIn(qualities=...)``, or with
      ``skip_ineligible`` (serve the next permitted version, or nothing). Every opt-in needs a reason.
    * A build whose snapshot scope says ``backtest_eligible`` false, or a trust state other than
      PROMOTED, or whose record carries no human approval, is refused at construction unless the
      caller passes ``research_only=True`` with a reason. A preview, and a build promoted in a dress
      rehearsal (``approved_by`` is ``REHEARSAL_APPROVER``, which is not a person's approval), are
      never eligible and are refused the same way. A scope that disagrees with the build's own
      record is refused outright.
    * ``provenance()`` records the snapshot ids, build ids, trust and eligibility, the opt-ins with
      their reason, the permitted qualities, and the count of refusals by quality tier (one per
      query and period where the readable version was not permitted).

Not here: the NSE results-announcement upgrade to ANNOUNCED that the research loader can apply
(``AnnouncementDates``) and session calendars other than the weekday rule
``[PLANNED — not yet implemented]``. Nothing in ``qe`` (engine, strategies, configs, books,
``qe.ai``) reads this module yet.
"""

from __future__ import annotations

from collections import Counter, OrderedDict, defaultdict
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
import re
from typing import Any
from zoneinfo import ZoneInfo

from qe.data.pinned_build import PinnedBuild, PinnedBuildError, check_columns, open_pinned_build

# ── the table, as declared in services/backtesting/reference_tables.py (FUNDAMENTALS, schema 1) ──
TABLE_PREFIX = "fundamentals/dataset="
SCHEMA_VERSION = 1
CORE_LINE_ITEMS = ("revenue", "gross_profit", "operating_income", "net_income", "eps_diluted", "total_assets",
                   "total_debt", "shareholders_equity", "operating_cash_flow", "capex")
COLUMN_NAMES = (
    "instrument_id", "symbol", "fiscal_year", "fiscal_period", "period_end", "reported_currency", "filing_date",
    "accepted_at", "available_at", "available_at_quality", "first_seen_at", "revision", "values_hash",
    *CORE_LINE_ITEMS, "extra",
    "provider", "provider_dataset", "raw_ref", "retrieved_at", "schema_version",
)  # fmt: skip

FILED, ANNOUNCED, FIRST_SEEN, ESTIMATED, NONE = "FILED", "ANNOUNCED", "FIRST_SEEN", "ESTIMATED", "NONE"
QUALITIES = (FILED, ANNOUNCED, FIRST_SEEN, ESTIMATED, NONE)
ELIGIBLE_BY_DEFAULT = (FILED, ANNOUNCED, FIRST_SEEN)
SESSION_OPEN: Mapping[str, tuple[time, ZoneInfo]] = {
    "US": (time(9, 30), ZoneInfo("America/New_York")),
    "NSE": (time(9, 15), ZoneInfo("Asia/Kolkata")),
}
SESSIONS = "weekday"  # the revision floor's session rule (the research loader's default)
ELIGIBLE_TRUST = "PROMOTED"
# Copied from REHEARSAL_APPROVER in services/backtesting/providers/registry.py (first defined in
# scripts/backtest/fmp_build_all.py); qe must not import backtesting. A parity test pins the copy.
# A build promoted in a dress rehearsal carries it as ``approved_by``: that is NOT a person's
# approval, so such a build is never eligible and is read only with the research opt-in.
REHEARSAL_APPROVER = "DRESS REHEARSAL - not an approval"

_FILE_RE = re.compile(r"^market=([^/]+)/statement=([^/]+)/freq=([^/]+)/symbol=([^/]+)/part-0\.parquet$")
FileKey = tuple[str, str, str, str]  # (market, statement, freq, symbol)
PeriodKey = tuple[int, str, date]  # (fiscal_year, fiscal_period, period_end)


class FundamentalsError(PinnedBuildError):
    """A pinned fundamentals build cannot be used as asked."""


class IneligibleData(FundamentalsError):
    """A query would read a version whose quality the caller has not opted in to."""


@dataclass(frozen=True)
class FundamentalsOptIn:
    """Explicit, recorded departures from the default. ``reason`` goes into ``provenance()``."""

    qualities: frozenset[str] = frozenset()  # beyond ELIGIBLE_BY_DEFAULT, e.g. {"ESTIMATED"}
    research_only: bool = False  # read builds that are not backtest-eligible PROMOTED builds
    skip_ineligible: bool = False  # serve the next permitted version instead of raising
    reason: str = ""

    def __post_init__(self) -> None:
        unknown = set(self.qualities) - set(QUALITIES)
        if unknown:
            raise FundamentalsError(f"unknown qualities {sorted(unknown)}; known {list(QUALITIES)}")
        departs = bool(set(self.qualities) - set(ELIGIBLE_BY_DEFAULT)) or self.research_only or self.skip_ineligible
        if departs and not self.reason.strip():
            raise FundamentalsError("an opt-in needs a reason (it is recorded in provenance)")


@dataclass(frozen=True)
class Version:
    revision: int
    first_seen_at: datetime
    values_hash: str
    build_id: str
    snapshot_id: str
    available_at: datetime | None
    quality: str
    row: Mapping[str, Any]


@dataclass(frozen=True)
class _Build:
    pinned: PinnedBuild
    dataset: str
    trust_state: str | None
    backtest_eligible: bool
    eligible: bool  # PROMOTED, backtest-eligible, approved by a person, not a preview or a rehearsal
    files: Mapping[FileKey, str]
    preview: bool = False
    rehearsal: bool = False  # approved_by is the dress-rehearsal marker, not a person


# ── time ─────────────────────────────────────────────────────────────────────
def session_open(market: str, day: date) -> datetime:
    """The open of the session on ``day`` (exchange local time) as a UTC timestamp."""
    if market not in SESSION_OPEN:
        raise FundamentalsError(f"no session rule for market {market!r} (known: {sorted(SESSION_OPEN)})")
    clock, tz = SESSION_OPEN[market]
    return datetime.combine(day, clock, tzinfo=tz).astimezone(UTC)


def _next_weekday(day: date) -> date:
    nxt = day + timedelta(days=1)
    while nxt.weekday() >= 5:
        nxt += timedelta(days=1)
    return nxt


def revision_floor(market: str, first_seen_at: datetime) -> datetime:
    """A version first seen at ``first_seen_at`` is usable from the next weekday's open, no earlier."""
    local = first_seen_at.astimezone(SESSION_OPEN[market][1]).date()
    return session_open(market, _next_weekday(local))


def number_revisions(observations: Iterable[tuple[datetime, str, str, str, Mapping[str, Any]]], *,
                     market: str) -> list[Version]:
    """Observations ``(first_seen_at, values_hash, build_id, snapshot_id, row)`` of ONE period ->
    its revisions, oldest first (rules in the module docstring)."""
    versions: list[Version] = []
    for seen, vhash, build_id, snapshot_id, row in sorted(observations, key=lambda o: (o[0], o[2])):
        if versions and versions[-1].values_hash == vhash:
            continue
        available_at, quality = row.get("available_at"), row.get("available_at_quality") or NONE
        if versions:
            floor = revision_floor(market, seen)
            if available_at is None or floor > available_at:
                available_at, quality = floor, FIRST_SEEN
        versions.append(Version(len(versions), seen, vhash, build_id, snapshot_id, available_at, quality, row))
    return versions


def pick_as_of(versions: Sequence[Version], cutoff: datetime,
               allowed: Callable[[Version], bool] = lambda v: True) -> Version | None:
    """The highest revision with ``available_at <= cutoff`` that ``allowed`` accepts, or None."""
    best = None
    for version in versions:
        if version.available_at is not None and version.available_at <= cutoff and allowed(version):
            best = version
    return best


# ── the loader ───────────────────────────────────────────────────────────────
def _open(lake_root: Path, snapshot_id: str, verify: bool) -> _Build:
    pinned = open_pinned_build(lake_root, snapshot_id, verify=verify)
    scope, meta = pinned.scope, pinned.meta
    where = f"{snapshot_id} (build {pinned.build_id})"
    table = str(meta.get("table", ""))
    if scope.get("kind") != "provider_build" or not table.startswith(TABLE_PREFIX):
        raise FundamentalsError(f"{where} pins a build of {table or scope.get('table')!r} "
                                f"({scope.get('kind')}), not of {TABLE_PREFIX}<dataset>")
    if scope.get("table") != table or scope.get("dataset") != meta.get("dataset"):
        raise FundamentalsError(f"{where}: the snapshot scope and the build record name different tables or datasets")
    if meta.get("schema_version") != SCHEMA_VERSION or scope.get("schema_version") != SCHEMA_VERSION:
        raise FundamentalsError(f"{where}: schema_version {meta.get('schema_version')!r}, this code reads "
                                f"{SCHEMA_VERSION}")
    approval = meta.get("approval") or {}
    trust, backtest = scope.get("trust_state"), scope.get("backtest_eligible")
    if (trust, backtest) != (approval.get("trust_state"), approval.get("backtest_eligible")):
        raise FundamentalsError(f"{where}: the snapshot scope says trust {trust!r}/backtest_eligible {backtest!r}, "
                                f"the build record says {approval.get('trust_state')!r}/"
                                f"{approval.get('backtest_eligible')!r}; refused")
    approved_by = str(approval.get("approved_by") or "").strip()
    rehearsal = approved_by == REHEARSAL_APPROVER
    preview = bool(meta.get("preview"))
    eligible = (backtest is True and trust == ELIGIBLE_TRUST and bool(approved_by) and not rehearsal
                and not preview)
    files: dict[FileKey, str] = {}
    for rel in pinned.files:
        match = _FILE_RE.match(rel)
        if match is None:
            raise FundamentalsError(f"{where}: unexpected file {rel!r}")
        files[(match.group(1), match.group(2), match.group(3), match.group(4))] = rel
    return _Build(pinned, str(meta.get("dataset", "")), trust, bool(backtest), eligible, files, preview, rehearsal)


class Fundamentals:
    """Pinned, point-in-time fundamentals over one or more snapshot ids."""

    def __init__(self, lake_root: str | Path, snapshot_ids: Sequence[str], *,
                 opt_in: FundamentalsOptIn | None = None, verify: bool = True, cache_files: int = 64):
        if not snapshot_ids:
            raise FundamentalsError("no snapshot given; the loader reads only pinned builds")
        if len(set(snapshot_ids)) != len(snapshot_ids):
            raise FundamentalsError(f"a snapshot is pinned twice: {list(snapshot_ids)}")
        self.lake_root = Path(lake_root)
        self.opt_in = opt_in or FundamentalsOptIn()
        self.builds = [_open(self.lake_root, s, verify) for s in snapshot_ids]
        ids = [b.pinned.build_id for b in self.builds]
        if len(set(ids)) != len(ids):
            raise FundamentalsError(f"a build is pinned twice (through different snapshots): {ids}")
        refused = [f"{b.pinned.snapshot_id} (build {b.pinned.build_id}, trust {b.trust_state}, "
                   f"backtest_eligible {b.backtest_eligible}"
                   + (", a dress rehearsal: not approved by a person" if b.rehearsal else "")
                   + (", a preview" if b.preview else "") + ")"
                   for b in self.builds if not b.eligible]
        if refused and not self.opt_in.research_only:
            raise FundamentalsError(f"not backtest-eligible: {'; '.join(refused)}. Pass "
                                    "FundamentalsOptIn(research_only=True, reason=...) to read them for research.")
        self._permitted = frozenset(ELIGIBLE_BY_DEFAULT) | frozenset(self.opt_in.qualities)
        self._cache: OrderedDict[tuple[str, str], list[dict[str, Any]]] = OrderedDict()
        self._cache_files = cache_files
        self._by_instrument: dict[tuple[str, str, str], dict[str, list[str]]] = {}
        self.refusals: Counter = Counter()  # quality of the version that was not served -> count

    # -- files -----------------------------------------------------------------------
    def _rows(self, build: _Build, rel: str) -> list[dict[str, Any]]:
        key = (build.pinned.build_id, rel)
        if key in self._cache:
            self._cache.move_to_end(key)
            return self._cache[key]
        table = build.pinned.read_parquet(rel)
        check_columns(table, COLUMN_NAMES, (str(SCHEMA_VERSION),), f"{build.pinned.snapshot_id}/{rel}")
        rows = table.to_pylist()
        self._cache[key] = rows
        if len(self._cache) > self._cache_files:
            self._cache.popitem(last=False)
        return rows

    def file_keys(self, market: str | None = None, statement: str | None = None,
                  freq: str | None = None) -> list[FileKey]:
        keys = {k for b in self.builds for k in b.files}
        return sorted(k for k in keys if (market is None or k[0] == market)
                      and (statement is None or k[1] == statement) and (freq is None or k[2] == freq))

    # -- versions --------------------------------------------------------------------
    def versions(self, market: str, statement: str, freq: str, symbol: str) -> dict[PeriodKey, list[Version]]:
        """Every version of every period of one (market, statement, freq, symbol), across the pinned builds."""
        if market not in SESSION_OPEN:
            raise FundamentalsError(f"no session rule for market {market!r} (known: {sorted(SESSION_OPEN)})")
        observations: dict[PeriodKey, list[tuple]] = defaultdict(list)
        for build in self.builds:
            rel = build.files.get((market, statement, freq, symbol))
            if rel is None:
                continue
            for row in self._rows(build, rel):
                key = (row["fiscal_year"], row["fiscal_period"], row["period_end"])
                observations[key].append((row["first_seen_at"], row["values_hash"], build.pinned.build_id,
                                          build.pinned.snapshot_id, row))
        return {key: number_revisions(obs, market=market)
                for key, obs in sorted(observations.items(), key=lambda kv: (kv[0][2], kv[0][0], kv[0][1]))}

    def cutoff(self, market: str, when: date | datetime) -> datetime:
        if isinstance(when, datetime):
            if when.tzinfo is None:
                raise FundamentalsError(f"{when!r} has no time zone; pass an aware datetime or a date")
            return when
        return session_open(market, when)

    def _pick(self, versions: Sequence[Version], cutoff: datetime, label: str) -> Version | None:
        would_read = pick_as_of(versions, cutoff)
        if would_read is None:
            return None
        chosen = pick_as_of(versions, cutoff, lambda v: v.quality in self._permitted)
        if chosen is not would_read:
            self.refusals[would_read.quality] += 1
            if not self.opt_in.skip_ineligible:
                raise IneligibleData(
                    f"{label}: the version available at {cutoff.isoformat()} is {would_read.quality}, which this "
                    f"load has not opted in to (permitted: {sorted(self._permitted)}). Opt in with "
                    "FundamentalsOptIn(qualities=...) or FundamentalsOptIn(skip_ineligible=True), with a reason.")
        return chosen

    @staticmethod
    def _serve(version: Version) -> dict[str, Any]:
        row = dict(version.row)
        row.update({"revision": version.revision, "available_at": version.available_at,
                    "available_at_quality": version.quality, "first_seen_at": version.first_seen_at,
                    "observed_in": version.build_id, "snapshot_id": version.snapshot_id})
        return row

    def as_of(self, market: str, statement: str, freq: str, symbol: str,
              when: date | datetime) -> list[dict[str, Any]]:
        """Per period, the highest permitted revision available at ``when``, oldest period first."""
        cutoff = self.cutoff(market, when)
        out = []
        for key, versions in self.versions(market, statement, freq, symbol).items():
            chosen = self._pick(versions, cutoff, f"{market} {statement} {freq} {symbol} {key[1]} {key[2]}")
            if chosen is not None:
                out.append(self._serve(chosen))
        return out

    def iter_as_of(self, market: str, statement: str, freq: str, when: date | datetime,
                   symbols: Iterable[str] | None = None) -> Iterator[dict[str, Any]]:
        """``as_of`` for every symbol (or the given ones), streamed symbol by symbol."""
        chosen = list(symbols) if symbols is not None else [k[3] for k in self.file_keys(market, statement, freq)]
        for symbol in chosen:
            yield from self.as_of(market, statement, freq, symbol, when)

    def symbols_for_instrument(self, instrument_id: str, market: str, statement: str, freq: str) -> list[str]:
        """The file symbols whose rows carry ``instrument_id`` (reads every file of that kind once)."""
        index_key = (market, statement, freq)
        if index_key not in self._by_instrument:
            index: dict[str, set[str]] = defaultdict(set)
            for build in self.builds:
                for (m, s, f, symbol), rel in build.files.items():
                    if (m, s, f) == index_key:
                        for row in self._rows(build, rel):
                            index[row["instrument_id"]].add(symbol)
            self._by_instrument[index_key] = {k: sorted(v) for k, v in index.items()}
        return self._by_instrument[index_key].get(instrument_id, [])

    def as_of_instrument(self, instrument_id: str, market: str, statement: str, freq: str,
                         when: date | datetime) -> list[dict[str, Any]]:
        """``as_of`` keyed by instrument id: versions are numbered per symbol file (as the research
        loader does), then only rows carrying ``instrument_id`` are served. One period served from
        two symbol files is refused: which one is right is not this loader's call."""
        out: dict[PeriodKey, dict[str, Any]] = {}
        for symbol in self.symbols_for_instrument(instrument_id, market, statement, freq):
            for row in self.as_of(market, statement, freq, symbol, when):
                if row["instrument_id"] != instrument_id:
                    continue
                key = (row["fiscal_year"], row["fiscal_period"], row["period_end"])
                if key in out:
                    raise FundamentalsError(f"{instrument_id} {statement} {freq} {key}: served from two symbol "
                                            f"files ({out[key]['symbol']}, {row['symbol']})")
                out[key] = row
        return [out[k] for k in sorted(out, key=lambda k: (k[2], k[0], k[1]))]

    # -- panel -----------------------------------------------------------------------
    def panel(self, line_item: str, dates: Sequence[date], *, market: str, statement: str, freq: str,
              symbols: Iterable[str] | None = None) -> Any:
        """A ``pandas.DataFrame`` (index: ``dates``, columns: symbols) of ``line_item`` from the LATEST
        period (by period end) served as of each date's session open. The value is that period's,
        NaN when the item is empty there; an older period's value is never carried forward."""
        import pandas as pd

        if line_item not in CORE_LINE_ITEMS:
            raise FundamentalsError(f"{line_item!r} is not a core line item ({list(CORE_LINE_ITEMS)})")
        chosen = list(symbols) if symbols is not None else [k[3] for k in self.file_keys(market, statement, freq)]
        days = list(dates)
        columns: dict[str, list[float]] = {}
        for symbol in chosen:
            periods = self.versions(market, statement, freq, symbol)
            values = []
            for day in days:
                cutoff = self.cutoff(market, day)
                latest: Version | None = None
                for key, versions in periods.items():  # oldest period first: the last one served wins
                    picked = self._pick(versions, cutoff, f"{market} {statement} {freq} {symbol} {key[1]} {key[2]}")
                    if picked is not None:
                        latest = picked
                value = None if latest is None else latest.row.get(line_item)
                values.append(float("nan") if value is None else float(value))
            columns[symbol] = values
        return pd.DataFrame(columns, index=pd.Index(days, name="date"), columns=chosen, dtype="float64")

    # -- provenance ------------------------------------------------------------------
    def provenance(self) -> dict[str, Any]:
        return {
            "snapshots": [{"snapshot_id": b.pinned.snapshot_id, "build_id": b.pinned.build_id,
                           "dataset": b.dataset, "trust_state": b.trust_state,
                           "backtest_eligible": b.backtest_eligible, "eligible": b.eligible,
                           "preview": b.preview, "rehearsal": b.rehearsal}
                          for b in self.builds],
            "permitted_qualities": sorted(self._permitted),
            "opt_in": {"qualities": sorted(self.opt_in.qualities), "research_only": self.opt_in.research_only,
                       "skip_ineligible": self.opt_in.skip_ineligible, "reason": self.opt_in.reason},
            "refusals": dict(self.refusals),
            "sessions": SESSIONS,
            "available_at": "stored",
        }
