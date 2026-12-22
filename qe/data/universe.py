"""Survivorship-free index membership for ``qe``, read only through pinned snapshots (story E16-S1).

Two snapshots, both required, no "latest":

    lake/reference/index_membership/dataset=sp500_constituent_history/build=<m>   (membership curator)
    lake/reference/instruments/build=<i>                                         (instrument master)

The membership build records the instruments build it was mapped with (its ``curator_version``
ends ``+instruments=<i>``). If that is not the pinned instruments build, the load fails closed.

    universe = IndexUniverse(lake_root, membership_snapshot="ds-…", instruments_snapshot="ds-…")
    on = universe.members_on(date(2010, 6, 30))
    on.ids               # {instrument_id: symbol as the index source gave it for that spell}
    on.unmapped          # members with no instrument id on that date (counted, never dropped)
    universe.provenance()

The rules are those of the research universe ``services/backtesting/us_universe.py`` (which this
module must agree with and must not import; parity is tested in ``tests/qe/test_qe_index_universe.py``):

    * every membership spell covering the date is a member, delisted names included; the raw
      symbol is always given; ``instrument_id`` is the one the curator resolved, or None
    * a spell whose start is not in the source (``change_reason`` starts with
      ``added: not in the source``) has no default: every query names ``include_unknown_start``.
      ``True`` counts it from its earliest possible start (the start of the source history,
      which is a lookahead/survivorship bias: the name is counted before it is proven a member);
      ``False`` leaves it out (which undercounts). The choice is in ``MembersOn``, in every
      coverage record, and in ``provenance()``
    * an id is given for a date only when its instrument row's DAY-precision dates cover the date
      (one ticker can pass between holders); otherwise the member has no id and ``withheld_id``
      names it. A row whose start is the holder's own rename INTO the ticker
      (``sources.validity_from == fmp_symbol_changes.new_symbol``) is checked from its listing
      date instead. Rows with YEAR or NONE precision are not identity evidence and are not checked
    * a membership row naming an id that the pinned instruments build does not hold is refused
      (the research universe lets it through as valid; here it fails closed)
    * no name is compared and nothing is guessed

Eligibility: a membership build whose snapshot scope says ``backtest_eligible`` false or a trust
other than PROMOTED, or that has no human approval, needs ``UniverseOptIn(research_only=True)``;
a preview build (either table) needs ``allow_preview=True``. A build promoted in a dress rehearsal
(``approved_by`` is ``REHEARSAL_APPROVER``: not a person's approval) is treated as a preview, and
so is an instruments build whose evidence (``source.references`` and ``source.enrichment`` in its
build record) includes a preview, unapproved or rehearsal build. Every opt-in needs a reason and
is in ``provenance()``, with the builds that needed it.

Not here ``[PLANNED — not yet implemented]``: following later renames for open unmapped spells
(``follow_renames``) and checking open spells against today's constituent list, both optional in
the research universe; other indices. Nothing in ``qe`` (engine, strategies, configs, books,
``qe.ai``) reads this module yet.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
import json
from pathlib import Path
from typing import Any

from qe.data.pinned_build import PinnedBuild, PinnedBuildError, check_columns, open_pinned_build

# ── the tables, as declared in services/backtesting (reference_tables.INDEX_MEMBERSHIP, instrument_master) ──
MEMBERSHIP_DATASET = "sp500_constituent_history"
MEMBERSHIP_TABLE = f"reference/index_membership/dataset={MEMBERSHIP_DATASET}"
MEMBERSHIP_SCHEMA_VERSION = 1
INDEX_ID = "SP500"
START_UNKNOWN_PREFIX = "added: not in the source"
MEMBERSHIP_COLUMNS = (
    "index_id", "instrument_id", "member_symbol_raw", "effective_from", "effective_to", "announced_date",
    "change_reason", "provider", "provider_dataset", "raw_ref", "retrieved_at", "schema_version",
)  # fmt: skip
INSTRUMENTS_TABLE = "reference/instruments"
INSTRUMENTS_SCHEMA_VERSIONS = (1, 2)
INSTRUMENT_COLUMNS = (
    "instrument_id", "id_basis", "isin", "venue", "market", "segment", "symbol", "symbol_resolution", "valid_from",
    "valid_to", "validity_precision", "first_lake_year", "last_lake_year", "has_year_gap", "name", "asset_type",
    "currency", "country", "sector", "industry", "classification_asof", "listing_date", "delisting_date",
    "provider_symbols", "sources", "lake_dirs", "schema_version",
)  # fmt: skip
DATA_FILE = "part-0.parquet"
MAPPED_WITH = "+instruments="
RENAMED_IN = "fmp_symbol_changes.new_symbol"
ELIGIBLE_TRUST = "PROMOTED"
# Copied from REHEARSAL_APPROVER in services/backtesting/providers/registry.py (first defined in
# scripts/backtest/fmp_build_all.py); qe must not import backtesting. A parity test pins the copy.
REHEARSAL_APPROVER = "DRESS REHEARSAL - not an approval"


class UniverseError(PinnedBuildError):
    """The pinned builds do not fit together, or one cannot be used as asked."""


@dataclass(frozen=True)
class UniverseOptIn:
    research_only: bool = False  # read a membership build that is not a backtest-eligible PROMOTED build
    allow_preview: bool = False  # read a preview build (unapproved quarantine data, scratch roots only)
    reason: str = ""

    def __post_init__(self) -> None:
        if (self.research_only or self.allow_preview) and not self.reason.strip():
            raise UniverseError("an opt-in needs a reason (it is recorded in provenance)")


@dataclass(frozen=True)
class Member:
    symbol_raw: str  # the ticker as the index source gave it for this spell
    instrument_id: str | None
    symbol: str | None  # the instrument row's own venue symbol, when an id is given
    effective_from: date
    effective_to: date | None
    start_known: bool
    withheld_id: str | None = None  # the spell's id, withheld because its row is not valid on the date


@dataclass(frozen=True)
class MembersOn:
    date: date
    members: tuple[Member, ...]
    ids: Mapping[str, str]  # instrument_id -> symbol_raw, for members with an id on the date
    include_unknown_start: bool  # the caller's choice for spells whose start the source does not give

    @property
    def mapped(self) -> int:
        return sum(1 for m in self.members if m.instrument_id)

    @property
    def unmapped(self) -> int:
        return sum(1 for m in self.members if not m.instrument_id)

    @property
    def withheld(self) -> int:
        return sum(1 for m in self.members if m.withheld_id)

    @property
    def start_unknown(self) -> int:
        return sum(1 for m in self.members if not m.start_known)

    @property
    def duplicate_ids(self) -> int:
        """Members whose id another member on the same date also has (two spells, one holder)."""
        return self.mapped - len(self.ids)


@dataclass(frozen=True)
class _Spell:
    symbol: str
    instrument_id: str | None
    effective_from: date
    effective_to: date | None
    start_known: bool

    def covers(self, day: date) -> bool:
        return self.effective_from <= day and (self.effective_to is None or day <= self.effective_to)


def _start_evidence(row: Mapping[str, Any]) -> str | None:
    try:
        return json.loads(row.get("sources") or "{}").get("validity_from")
    except (TypeError, ValueError, AttributeError):
        return None


def valid_on(row: Mapping[str, Any] | None, on: date) -> bool:
    """Did this instrument exist on ``on``, as far as its row's DAY-precision evidence says?"""
    if row is None or row.get("validity_precision") != "DAY":
        return True
    start, end = row.get("valid_from"), row.get("valid_to")
    if _start_evidence(row) == RENAMED_IN:
        start = row.get("listing_date")
    return (start is None or start <= on) and (end is None or on <= end)


def _rehearsal(approval: Mapping[str, Any] | None) -> bool:
    return str((approval or {}).get("approved_by") or "").strip() == REHEARSAL_APPROVER


def _approved(meta: Mapping[str, Any]) -> bool:
    approval = meta.get("approval") or {}
    gate = meta.get("gate") or {}
    return (approval.get("trust_state") == ELIGIBLE_TRUST and approval.get("backtest_eligible") is True
            and bool(approval.get("approved_by")) and not _rehearsal(approval) and gate.get("verdict") == "PASS")


def unapproved_evidence(meta: Mapping[str, Any]) -> list[str]:
    """The evidence an instruments build was made from that no person approved: each entry of
    ``source.references`` and ``source.enrichment`` that is a preview, has no approver, or was
    promoted in a dress rehearsal. Empty when every piece of evidence carries a person's approval."""
    source = meta.get("source") or {}
    if not isinstance(source, Mapping):
        return ["source (unreadable)"]
    evidence: list[tuple[str, Any]] = []
    references = source.get("references") or {}
    if not isinstance(references, Mapping):
        return ["source.references (unreadable)"]
    evidence.extend((f"references.{k}", v) for k, v in sorted(references.items()))
    if source.get("enrichment"):
        evidence.append(("enrichment", source["enrichment"]))
    out = []
    for name, record in evidence:
        if not isinstance(record, Mapping):
            out.append(f"{name} (unreadable)")
            continue
        approval = record.get("approval")
        approval = approval if isinstance(approval, Mapping) else None
        why = ("preview" if record.get("preview") else "dress rehearsal" if _rehearsal(approval)
               else "no approval" if not (approval or {}).get("approved_by") else None)
        if why:
            out.append(f"{name} (build {record.get('build_id')}: {why})")
    return out


class IndexUniverse:
    """S&P 500 members on a date, from a pinned membership build and the pinned instruments build it
    was mapped with."""

    def __init__(self, lake_root: str | Path, *, membership_snapshot: str, instruments_snapshot: str,
                 opt_in: UniverseOptIn | None = None, verify: bool = True):
        if not membership_snapshot or not instruments_snapshot:
            raise UniverseError("pin both snapshots: membership_snapshot and instruments_snapshot")
        self.lake_root = Path(lake_root)
        self.opt_in = opt_in or UniverseOptIn()
        self._unknown_start_choices: set[bool] = set()
        self.membership = open_pinned_build(self.lake_root, membership_snapshot, verify=verify)
        self.instruments = open_pinned_build(self.lake_root, instruments_snapshot, verify=verify)
        self._check_membership(self.membership)
        self._check_instruments(self.instruments)
        mapped_with = str(self.membership.meta.get("curator_version") or "").partition(MAPPED_WITH)[2]
        if mapped_with != self.instruments.build_id:
            raise UniverseError(f"membership build {self.membership.build_id} was mapped with instruments build "
                                f"{mapped_with or 'none'}, not the pinned {self.instruments.build_id}; pin that one, "
                                "or curate the membership again with this instruments build")

        table = self.instruments.read_parquet(DATA_FILE)
        check_columns(table, INSTRUMENT_COLUMNS, tuple(str(v) for v in INSTRUMENTS_SCHEMA_VERSIONS),
                      f"{instruments_snapshot}/{DATA_FILE}")
        self._instruments = {r["instrument_id"]: r for r in table.to_pylist()}

        rows: list[dict[str, Any]] = []
        for rel in sorted(self.membership.files):
            part = self.membership.read_parquet(rel)
            check_columns(part, MEMBERSHIP_COLUMNS, (str(MEMBERSHIP_SCHEMA_VERSION),), f"{membership_snapshot}/{rel}")
            rows.extend(part.to_pylist())
        if any(r["index_id"] != INDEX_ID for r in rows):
            raise UniverseError(f"the membership rows are not all {INDEX_ID}")
        missing = sorted({r["instrument_id"] for r in rows if r["instrument_id"]} - set(self._instruments))
        if missing:
            raise UniverseError(f"membership names {len(missing)} id(s) the pinned instruments build "
                                f"{self.instruments.build_id} does not hold: {missing[:5]}")
        self._spells = tuple(_Spell(r["member_symbol_raw"], r["instrument_id"], r["effective_from"], r["effective_to"],
                                    not (r.get("change_reason") or "").startswith(START_UNKNOWN_PREFIX))
                             for r in rows)

    # ── checks ───────────────────────────────────────────────────────────────
    def _check_membership(self, pinned: PinnedBuild) -> None:
        scope, meta = pinned.scope, pinned.meta
        where = f"{pinned.snapshot_id} (build {pinned.build_id})"
        if (scope.get("kind"), scope.get("table"), meta.get("table")) != (
                "provider_build", MEMBERSHIP_TABLE, MEMBERSHIP_TABLE):
            raise UniverseError(f"{where} is not a provider build of {MEMBERSHIP_TABLE}")
        if (scope.get("dataset"), meta.get("dataset")) != (MEMBERSHIP_DATASET, MEMBERSHIP_DATASET):
            raise UniverseError(f"{where} is not a build of dataset {MEMBERSHIP_DATASET}")
        if meta.get("schema_version") != MEMBERSHIP_SCHEMA_VERSION:
            raise UniverseError(f"{where}: schema_version {meta.get('schema_version')!r}, this code reads "
                                f"{MEMBERSHIP_SCHEMA_VERSION}")
        approval = meta.get("approval") or {}
        if (scope.get("trust_state"), scope.get("backtest_eligible")) != (
                approval.get("trust_state"), approval.get("backtest_eligible")):
            raise UniverseError(f"{where}: the snapshot scope and the build record disagree on trust or eligibility")
        if meta.get("preview") and not self.opt_in.allow_preview:
            raise UniverseError(f"{where} is a preview of unapproved data; UniverseOptIn(allow_preview=True, "
                                "reason=...) reads it")
        if _rehearsal(approval) and not self.opt_in.allow_preview:
            raise UniverseError(f"{where} was promoted in a dress rehearsal (approved_by {REHEARSAL_APPROVER!r}), "
                                "which is not a person's approval; it is treated as a preview. "
                                "UniverseOptIn(allow_preview=True, reason=...) reads it")
        if (not meta.get("preview") and not _rehearsal(approval) and not _approved(meta)
                and not self.opt_in.research_only):
            raise UniverseError(f"{where} is not backtest-eligible (trust {scope.get('trust_state')!r}, "
                                f"backtest_eligible {scope.get('backtest_eligible')!r}); "
                                "UniverseOptIn(research_only=True, reason=...) reads it for research")

    def _check_instruments(self, pinned: PinnedBuild) -> None:
        scope, meta = pinned.scope, pinned.meta
        where = f"{pinned.snapshot_id} (build {pinned.build_id})"
        if (scope.get("kind"), scope.get("table"), meta.get("table")) != (
                "reference_table", INSTRUMENTS_TABLE, INSTRUMENTS_TABLE):
            raise UniverseError(f"{where} is not a build of {INSTRUMENTS_TABLE}")
        if meta.get("schema_version") not in INSTRUMENTS_SCHEMA_VERSIONS:
            raise UniverseError(f"{where}: schema_version {meta.get('schema_version')!r}, this code reads "
                                f"{list(INSTRUMENTS_SCHEMA_VERSIONS)}")
        if set(pinned.files) != {DATA_FILE}:
            raise UniverseError(f"{where}: expected exactly {DATA_FILE}, found {sorted(pinned.files)}")
        if meta.get("preview") and not self.opt_in.allow_preview:
            raise UniverseError(f"{where} is a preview built from unapproved data; UniverseOptIn(allow_preview=True, "
                                "reason=...) reads it")
        unapproved = unapproved_evidence(meta)
        if unapproved and not self.opt_in.allow_preview:
            raise UniverseError(f"{where} was built from evidence no person approved: {'; '.join(unapproved)}. "
                                "It is treated as a preview; UniverseOptIn(allow_preview=True, reason=...) reads it")

    # ── members ──────────────────────────────────────────────────────────────
    def _choice(self, include_unknown_start: Any) -> bool:
        if not isinstance(include_unknown_start, bool):
            raise UniverseError("include_unknown_start must be True or False: True counts spells whose start the "
                                "source does not give from the start of its history (lookahead/survivorship bias), "
                                "False leaves them out (undercounts)")
        self._unknown_start_choices.add(include_unknown_start)
        return include_unknown_start

    def members(self, on: date, *, include_unknown_start: bool) -> list[Member]:
        include_unknown_start = self._choice(include_unknown_start)
        out = []
        for spell in self._spells:
            if not spell.covers(on) or (not include_unknown_start and not spell.start_known):
                continue
            instrument, withheld = spell.instrument_id, None
            if instrument is not None and not valid_on(self._instruments.get(instrument), on):
                instrument, withheld = None, instrument
            symbol = self._instruments[instrument]["symbol"] if instrument else None
            out.append(Member(spell.symbol, instrument, symbol, spell.effective_from, spell.effective_to,
                              spell.start_known, withheld))
        return sorted(out, key=lambda m: (m.symbol_raw, m.effective_from))

    def members_on(self, on: date, *, include_unknown_start: bool) -> MembersOn:
        members = tuple(self.members(on, include_unknown_start=include_unknown_start))
        ids: dict[str, str] = {}
        for m in members:
            if m.instrument_id and m.instrument_id not in ids:
                ids[m.instrument_id] = m.symbol_raw
        return MembersOn(on, members, ids, include_unknown_start)

    def instrument_ids(self, on: date, *, include_unknown_start: bool) -> dict[str, str]:
        """``{instrument_id: symbol_raw}`` of the members with an id on ``on``. Members without one
        are not in this mapping: read ``members_on(on).unmapped`` for how many there are."""
        return dict(self.members_on(on, include_unknown_start=include_unknown_start).ids)

    def coverage_on(self, day: date, *, include_unknown_start: bool) -> dict[str, Any]:
        """The research universe's coverage record for one date (no renames followed)."""
        members = self.members(day, include_unknown_start=include_unknown_start)
        with_id = [m for m in members if m.instrument_id]
        basis = [self._instruments.get(m.instrument_id, {}) for m in with_id]
        return {
            "date": day.isoformat(),
            "members": len(members),
            "with_instrument_id": len(with_id),
            "share_with_instrument_id": round(len(with_id) / len(members), 4) if members else None,
            "isin_basis": sum(1 for r in basis if r.get("id_basis") == "ISIN"),
            "symbol_basis": sum(1 for r in basis if r.get("id_basis") == "SYMBOL"),
            "id_row_without_dates": sum(1 for r in basis if r.get("validity_precision") == "NONE"),
            "without_instrument_id": len(members) - len(with_id),
            "start_unknown": sum(1 for m in members if not m.start_known),
            "via_rename": 0,
            "id_withheld_outside_validity": sum(1 for m in members if m.withheld_id),
            "include_unknown_start": include_unknown_start,
        }

    def provenance(self) -> dict[str, Any]:
        enrichment = (self.instruments.scope or {}).get("enrichment")
        return {
            "membership": {"snapshot_id": self.membership.snapshot_id, "build_id": self.membership.build_id,
                           "curator_version": self.membership.meta.get("curator_version"),
                           "trust_state": self.membership.scope.get("trust_state"),
                           "backtest_eligible": self.membership.scope.get("backtest_eligible"),
                           "preview": bool(self.membership.meta.get("preview")),
                           "rehearsal": _rehearsal(self.membership.meta.get("approval"))},
            "instruments": {"snapshot_id": self.instruments.snapshot_id, "build_id": self.instruments.build_id,
                            "schema_version": self.instruments.meta.get("schema_version"),
                            "source": self.instruments.scope.get("source"), "enrichment": enrichment,
                            "preview": bool(self.instruments.meta.get("preview")),
                            "unapproved_evidence": unapproved_evidence(self.instruments.meta)},
            "opt_in": {"research_only": self.opt_in.research_only, "allow_preview": self.opt_in.allow_preview,
                       "reason": self.opt_in.reason},
            "spells": len(self._spells),
            "include_unknown_start": sorted(self._unknown_start_choices),  # every choice queried so far
            "renames_followed": False,
        }
