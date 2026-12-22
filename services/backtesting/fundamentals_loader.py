"""Point-in-time fundamentals loader, and the re-pull comparison (stories E11-S2, E15-S2).

A loader is pinned to an explicit list of fundamentals builds (``lake/fundamentals/dataset=<d>/
build=<id>/``). Each build is ONE observation of FMP's view, taken when its ingest was retrieved.
The loader unions the builds, numbers the versions of each period (``pit.number_revisions``) and
answers "what did we know at time T": per period, the highest revision whose ``available_at`` is
on or before T.

    loader = FundamentalsLoader([build_dir_1, build_dir_2])
    rows = loader.as_of("US", "income", "quarter", "AAPL", date(2020, 3, 2))
    for row in loader.iter_as_of("US", "income", "annual", date(2015, 6, 1)): ...
    loader.provenance()          # build ids, opt-ins, announcement source, refusals -> run journal

Rules:
    * Each build is verified against its ``_build.json`` ONCE, when the loader opens it (not per
      file, which is what ``reference_tables.read_table`` does). Every file read afterwards is
      checked for the table's schema version and column set.
    * A build whose recorded approval is not backtest-eligible (Indian statements are
      RESEARCH_ONLY; an unpromoted preview has no approval at all) is refused unless the caller
      passes ``OptIn(research_only=True)``.
    * Only FILED, ANNOUNCED and FIRST_SEEN versions are served by default. ``OptIn(qualities=…)``
      adds ESTIMATED (or NONE). When the version a query WOULD read (the highest revision available
      at T, whatever its quality) is not permitted, the loader raises ``IneligibleData`` — "a study
      that reads ESTIMATED or NONE rows without the opt-in fails at load" (doc 11 §8) — unless the
      caller passed ``OptIn(skip_ineligible=True)``, in which case the next permitted version (or
      nothing) is served and the refusal is counted. Every opt-in is in ``provenance()``.
    * ``as_of`` given a ``date`` uses that date's session open in the market's time zone as the
      cutoff (``pit.session_open``); a timezone-aware ``datetime`` is used as is.
    * An optional ``AnnouncementDates`` (story E11-S4) upgrades NSE rows to ANNOUNCED before the
      versions are numbered; see ``announcement_dates``.
    * Memory is bounded: files are read on demand, one (market, statement, freq, symbol) at a time,
      with a small LRU cache; ``iter_as_of`` streams symbol by symbol.

``compare_observations`` / ``compare_builds`` are the re-pull comparison (E15-S2): two
observations of the same periods, classified as unchanged, values changed, only the field set
changed, only metadata (filing date, currency) changed, or present on one side only.

pyarrow is imported only when a file is read.
"""

from __future__ import annotations

from collections import Counter, OrderedDict, defaultdict
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
import json
from pathlib import Path, PurePosixPath
import re
from typing import Any

from backtesting import pit
from backtesting.announcement_dates import AnnouncementDates
from backtesting.providers.promote import BUILD_META, verify_build
from backtesting.reference_tables import CORE_LINE_ITEMS, FUNDAMENTALS, ReferenceTableError

_FILE_RE = re.compile(r"^market=([^/]+)/statement=([^/]+)/freq=([^/]+)/symbol=([^/]+)/part-0\.parquet$")
# One file holds one symbol, so a period is (fiscal_year, fiscal_period, period_end) within it. instrument_id is
# not part of the key: a later instrument build may give the same listing a new id (an ISIN found later).
PeriodKey = tuple[int, str, date]
FileKey = tuple[str, str, str, str]  # (market, statement, freq, symbol)


class FundamentalsLoadError(ReferenceTableError):
    """A pinned build cannot be used as asked."""


class IneligibleData(FundamentalsLoadError):
    """A query would read a version whose quality the caller has not opted in to."""


@dataclass(frozen=True)
class OptIn:
    """Explicit, recorded departures from the default. ``reason`` goes into the run journal."""

    qualities: frozenset[str] = frozenset()  # beyond ELIGIBLE_BY_DEFAULT, e.g. {"ESTIMATED"}
    research_only: bool = False  # allow builds whose approval is not backtest-eligible
    skip_ineligible: bool = False  # serve the next permitted version instead of raising
    reason: str = ""

    def __post_init__(self) -> None:
        unknown = set(self.qualities) - set(pit.QUALITIES)
        if unknown:
            raise FundamentalsLoadError(f"unknown qualities {sorted(unknown)}; known {list(pit.QUALITIES)}")
        if (self.qualities - set(pit.ELIGIBLE_BY_DEFAULT) or self.research_only or self.skip_ineligible) \
                and not self.reason.strip():
            raise FundamentalsLoadError("an opt-in needs a reason (it is recorded in the run journal)")


@dataclass(frozen=True)
class PinnedBuild:
    build_id: str
    build_dir: Path
    dataset: str
    backtest_eligible: bool
    trust_state: str | None
    files: Mapping[FileKey, str]


def open_build(build_dir: Path) -> PinnedBuild:
    """Verify a build once and index its files by (market, statement, freq, symbol)."""
    build_dir = Path(build_dir)
    problems = verify_build(build_dir)
    if problems:
        raise FundamentalsLoadError(f"{build_dir} does not match its own record: {'; '.join(problems[:3])}")
    meta = json.loads((build_dir / BUILD_META).read_text(encoding="utf-8"))
    table = str(meta.get("table", ""))
    if not table.startswith(f"{FUNDAMENTALS.table}/") and table != FUNDAMENTALS.table:
        raise FundamentalsLoadError(f"{build_dir} is a build of {table!r}, not of {FUNDAMENTALS.table}")
    if meta.get("schema_version") != FUNDAMENTALS.schema_version:
        raise FundamentalsLoadError(f"{build_dir}: schema_version {meta.get('schema_version')!r}, this code reads "
                                    f"{FUNDAMENTALS.schema_version}")
    files: dict[FileKey, str] = {}
    for entry in meta.get("files", []):
        match = _FILE_RE.match(entry["path"])
        if match is None:
            raise FundamentalsLoadError(f"{build_dir}: unexpected file {entry['path']!r}")
        files[(match.group(1), match.group(2), match.group(3), match.group(4))] = entry["path"]
    approval = meta.get("approval") or {}
    return PinnedBuild(str(meta.get("build_id") or build_dir.name.removeprefix("build=")), build_dir,
                       str(meta.get("dataset", "")), bool(approval.get("backtest_eligible", False)),
                       approval.get("trust_state"), files)


def read_rows(build: PinnedBuild, rel: str) -> list[dict[str, Any]]:
    """One file of a verified build, checked for schema version and columns (not re-verified)."""
    import pyarrow.parquet as pq

    path = build.build_dir / PurePosixPath(rel)
    table = pq.read_table(path, partitioning=None)
    version = (table.schema.metadata or {}).get(b"schema_version", b"").decode()
    if version != str(FUNDAMENTALS.schema_version):
        raise FundamentalsLoadError(f"{build.build_id}/{rel}: schema_version {version or 'missing'!r}")
    if tuple(table.column_names) != FUNDAMENTALS.column_names():
        raise FundamentalsLoadError(f"{build.build_id}/{rel}: columns differ from the declared schema")
    return table.to_pylist()


def period_key(row: Mapping[str, Any]) -> PeriodKey:
    return (row["fiscal_year"], row["fiscal_period"], row["period_end"])


class FundamentalsLoader:
    def __init__(self, build_dirs: Sequence[Path], *, opt_in: OptIn | None = None,
                 announcements: AnnouncementDates | None = None,
                 sessions: Mapping[str, pit.Sessions] | None = None, cache_files: int = 64):
        if not build_dirs:
            raise FundamentalsLoadError("no build given; a loader is pinned to explicit builds")
        self.opt_in = opt_in or OptIn()
        self.announcements = announcements
        self._sessions = dict(sessions or {})
        self.builds = [open_build(d) for d in build_dirs]
        ids = [b.build_id for b in self.builds]
        if len(set(ids)) != len(ids):
            raise FundamentalsLoadError(f"a build is pinned twice: {ids}")
        refused = [b.build_id for b in self.builds if not b.backtest_eligible]
        if refused and not self.opt_in.research_only:
            raise FundamentalsLoadError(
                f"build(s) {refused} are not backtest-eligible (RESEARCH_ONLY, or not promoted). Pass "
                "OptIn(research_only=True, reason=...) to read them for research.")
        self._permitted = set(pit.ELIGIBLE_BY_DEFAULT) | set(self.opt_in.qualities)
        self._cache: OrderedDict[tuple[str, str], list[dict[str, Any]]] = OrderedDict()
        self._cache_files = cache_files
        self.refusals: Counter = Counter()  # quality of the version that was not served -> count
        self.upgraded_to_announced = 0

    # -- helpers -------------------------------------------------------------------
    def sessions(self, market: str) -> pit.Sessions:
        return self._sessions.get(market) or pit.WeekdaySessions()

    def _rows(self, build: PinnedBuild, rel: str) -> list[dict[str, Any]]:
        key = (build.build_id, rel)
        if key in self._cache:
            self._cache.move_to_end(key)
            return self._cache[key]
        rows = read_rows(build, rel)
        self._cache[key] = rows
        if len(self._cache) > self._cache_files:
            self._cache.popitem(last=False)
        return rows

    def file_keys(self, market: str | None = None, statement: str | None = None,
                  freq: str | None = None) -> list[FileKey]:
        keys = {k for b in self.builds for k in b.files}
        return sorted(k for k in keys if (market is None or k[0] == market) and (statement is None or k[1] == statement)
                      and (freq is None or k[2] == freq))

    def _announce(self, market: str, freq: str, row: dict[str, Any]) -> dict[str, Any]:
        if self.announcements is None or market != pit.NSE or row["available_at_quality"] not in (
                pit.FIRST_SEEN, pit.ESTIMATED, pit.NONE):
            return row
        announced = self.announcements.lookup(row["symbol"], row["period_end"])
        if announced is None:
            return row
        avail = pit.derive_available_at(market=market, freq=freq, period_end=row["period_end"],
                                        announcement_date=announced, first_seen_at=row["first_seen_at"],
                                        retrieved_at=row["retrieved_at"], sessions=self.sessions(market))
        if avail.quality != pit.ANNOUNCED:
            return row
        self.upgraded_to_announced += 1
        return {**row, "available_at": avail.available_at, "available_at_quality": pit.ANNOUNCED,
                "announcement_date": announced}

    # -- versions --------------------------------------------------------------------
    def versions(self, market: str, statement: str, freq: str, symbol: str) -> dict[PeriodKey, list[pit.Version]]:
        """Every version of every period of one (market, statement, freq, symbol), across the pinned builds."""
        observations: dict[PeriodKey, list[pit.Observation]] = defaultdict(list)
        for build in self.builds:
            rel = build.files.get((market, statement, freq, symbol))
            if rel is None:
                continue
            for row in self._rows(build, rel):
                row = self._announce(market, freq, row)
                observations[period_key(row)].append(
                    pit.Observation(row["first_seen_at"], row["values_hash"], build.build_id, row))
        return {key: pit.number_revisions(obs, market=market, sessions=self.sessions(market))
                for key, obs in sorted(observations.items(), key=lambda kv: (kv[0][2], kv[0][0], kv[0][1]))}

    def _cutoff(self, market: str, when: date | datetime) -> datetime:
        if isinstance(when, datetime):
            if when.tzinfo is None:
                raise FundamentalsLoadError(f"{when!r} has no time zone; pass an aware datetime or a date")
            return when
        return pit.session_open(market, when)

    def _serve(self, version: pit.Version, symbol: str) -> dict[str, Any]:
        row = dict(version.row)
        row.update({"revision": version.revision, "available_at": version.available_at,
                    "available_at_quality": version.quality, "first_seen_at": version.first_seen_at,
                    "observed_in": version.source})
        return row

    def as_of(self, market: str, statement: str, freq: str, symbol: str, when: date | datetime) -> list[dict[str, Any]]:
        """Per period, the highest permitted revision available at ``when``, oldest period first."""
        cutoff = self._cutoff(market, when)
        out = []
        for key, versions in self.versions(market, statement, freq, symbol).items():
            would_read = pit.pick_as_of(versions, cutoff, allowed=lambda v: True)
            if would_read is None:
                continue
            chosen = pit.pick_as_of(versions, cutoff, allowed=lambda v: v.quality in self._permitted)
            if chosen is not would_read:
                self.refusals[would_read.quality] += 1
                if not self.opt_in.skip_ineligible:
                    raise IneligibleData(
                        f"{market} {statement} {freq} {symbol} {key[1]} {key[2]}: the version available at "
                        f"{cutoff.isoformat()} is {would_read.quality}, which this load has not opted in to "
                        f"(permitted: {sorted(self._permitted)}). Opt in with OptIn(qualities=...) or "
                        "OptIn(skip_ineligible=True), with a reason.")
                if chosen is None:
                    continue
            out.append(self._serve(chosen, symbol))
        return out

    def iter_as_of(self, market: str, statement: str, freq: str, when: date | datetime,
                   symbols: Iterable[str] | None = None) -> Iterator[dict[str, Any]]:
        """``as_of`` for every symbol (or the given ones), streamed symbol by symbol."""
        chosen = list(symbols) if symbols is not None else [k[3] for k in self.file_keys(market, statement, freq)]
        for symbol in chosen:
            yield from self.as_of(market, statement, freq, symbol, when)

    def provenance(self) -> dict[str, Any]:
        return {
            "builds": [{"build_id": b.build_id, "dataset": b.dataset, "trust_state": b.trust_state,
                        "backtest_eligible": b.backtest_eligible} for b in self.builds],
            "permitted_qualities": sorted(self._permitted),
            "opt_in": {"qualities": sorted(self.opt_in.qualities), "research_only": self.opt_in.research_only,
                       "skip_ineligible": self.opt_in.skip_ineligible, "reason": self.opt_in.reason},
            "announcements": self.announcements.source if self.announcements else None,
            "upgraded_to_announced": self.upgraded_to_announced,
            "refusals": dict(self.refusals),
            "sessions": {m: s.name for m, s in sorted(self._sessions.items())} or "weekday",
        }


def write_preview_build(root: Path, *, dataset: str, build_id: str, rows_by_file: Mapping[str, Sequence[Mapping[str, Any]]],
                        created_utc: str, approval: Mapping[str, Any] | None = None) -> Path:
    """Write curated rows as a build directory OUTSIDE any lake root (previews, tests).

    Same file format and ``_build.json`` as ``promote`` writes, so the loader reads it the same way.
    It carries no approval unless one is given, so the loader treats it as research-only. Refuses
    any path with a ``lake``/``lake_v2``/``lake_archive``/``quarantine`` component.
    """
    from backtesting.providers.promote import commit_build, write_parquet_files

    root = Path(root)
    if {"lake", "lake_v2", "lake_archive", "quarantine"} & set(root.resolve().parts):
        raise FundamentalsLoadError(f"{root} is inside a lake or the quarantine area; previews are written elsewhere")
    table = f"{FUNDAMENTALS.table}/dataset={dataset}"

    def write(tmp: Path) -> list[dict[str, Any]]:
        return write_parquet_files(FUNDAMENTALS.all_columns(), rows_by_file, tmp,
                                   metadata={"schema_version": str(FUNDAMENTALS.schema_version), "table": table,
                                             "provider_dataset": dataset, "build_id": build_id})

    def meta_for(files: list[dict[str, Any]]) -> dict[str, Any]:
        return {"build_id": build_id, "provider": "fmp", "dataset": dataset, "lake": FUNDAMENTALS.lake,
                "table": table, "schema_version": FUNDAMENTALS.schema_version, "approval": dict(approval or {}),
                "rows": sum(f["rows"] for f in files), "files": files, "created_utc": created_utc, "preview": True}

    commit_build(root, build_id, write, meta_for)
    return root / f"build={build_id}"


# ── re-pull comparison (E15-S2) ──────────────────────────────────────────────
UNCHANGED, VALUES_CHANGED, FIELDS_ONLY, METADATA_ONLY, ONLY_A, ONLY_B = (
    "UNCHANGED", "VALUES_CHANGED", "FIELDS_ONLY", "METADATA_ONLY", "ONLY_A", "ONLY_B")
ObsKey = tuple[str, str, str, str, int, str, date]  # (market, statement, freq, symbol, fy, fp, period_end)


def _payload(row: Mapping[str, Any]) -> dict[str, str]:
    return pit.hash_payload(row, CORE_LINE_ITEMS)


@dataclass
class Comparison:
    label_a: str
    label_b: str
    counts: Counter = field(default_factory=Counter)
    by_year: dict[int, Counter] = field(default_factory=lambda: defaultdict(Counter))  # period_end year
    by_field: Counter = field(default_factory=Counter)  # changed value -> count
    examples: list[dict[str, Any]] = field(default_factory=list)

    def as_dict(self, examples: int = 50) -> dict[str, Any]:
        compared = sum(self.counts[k] for k in (UNCHANGED, VALUES_CHANGED, FIELDS_ONLY, METADATA_ONLY))
        changed = self.counts[VALUES_CHANGED]
        return {"a": self.label_a, "b": self.label_b, "compared_in_both": compared,
                "values_changed_share": round(changed / compared, 6) if compared else None,
                "counts": dict(sorted(self.counts.items())),
                "by_period_end_year": {str(y): dict(sorted(c.items())) for y, c in sorted(self.by_year.items())},
                "most_changed_fields": dict(self.by_field.most_common(25)),
                "examples": self.examples[:examples]}


def classify(a: Mapping[str, Any], b: Mapping[str, Any]) -> tuple[str, list[str]]:
    """How two observations of one period differ: (category, changed fields)."""
    pa, pb = _payload(a), _payload(b)
    if pa == pb:
        same_meta = all(a.get(k) == b.get(k) for k in ("filing_date", "reported_currency"))
        return (UNCHANGED if same_meta else METADATA_ONLY), [] if same_meta else ["filing_date"]
    common = set(pa) & set(pb)
    changed = sorted(k for k in common if pa[k] != pb[k])
    if changed:
        return VALUES_CHANGED, changed
    return FIELDS_ONLY, sorted(set(pa) ^ set(pb))


def compare_observations(a: Iterable[tuple[ObsKey, Mapping[str, Any]]], b: Iterable[tuple[ObsKey, Mapping[str, Any]]],
                         *, label_a: str = "a", label_b: str = "b", examples: int = 200) -> Comparison:
    """Compare two observations of the same datasets, period by period."""
    left = dict(a)
    out = Comparison(label_a, label_b)
    seen = set()
    for key, row_b in b:
        seen.add(key)
        row_a = left.get(key)
        if row_a is None:
            out.counts[ONLY_B] += 1
            out.by_year[key[6].year][ONLY_B] += 1
            continue
        category, fields = classify(row_a, row_b)
        out.counts[category] += 1
        out.by_year[key[6].year][category] += 1
        if category == VALUES_CHANGED:
            pa, pb = _payload(row_a), _payload(row_b)
            out.by_field.update(fields)
            if len(out.examples) < examples:
                out.examples.append({"key": [str(k) for k in key],
                                     "changed": {f: [pa.get(f), pb.get(f)] for f in fields[:10]}})
    for key in set(left) - seen:
        out.counts[ONLY_A] += 1
        out.by_year[key[6].year][ONLY_A] += 1
    return out


def build_observations(build_dir: Path) -> Iterator[tuple[ObsKey, dict[str, Any]]]:
    """Every row of one build (verified once) as (key, row)."""
    build = open_build(build_dir)
    for (market, statement, freq, symbol), rel in sorted(build.files.items()):
        for row in read_rows(build, rel):
            yield (market, statement, freq, symbol, row["fiscal_year"], row["fiscal_period"], row["period_end"]), row


def compare_builds(build_a: Path, build_b: Path) -> Comparison:
    """The re-pull comparison between two builds of the same dataset(s)."""
    return compare_observations(build_observations(build_a), build_observations(build_b),
                                label_a=Path(build_a).name, label_b=Path(build_b).name)
