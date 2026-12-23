"""FMP enrichment of the instrument master (story E12-S1, ADR-049).

``instrument_master.py`` builds the table from our own evidence. This module adds what
FMP's bulk profile list can add — a missing ISIN, sector, industry, the BSE
cross-listing, the US exchange — under rules that keep our evidence in charge. FMP
enriches the table; it never defines it.

Where the profiles come from (``load_profiles``):

    PromotedProfiles   a promoted build of ``lake/reference/fmp_profiles`` under the same
                       data root, verified against its own record before it is read.
                       The only source ``instrument_master.build`` accepts.
    PreviewProfiles    an UNAPPROVED quarantine ingest of ``profile_bulk``, read through
                       the same curator, nothing written. For ``plan`` and the report
                       only, so the operator can see the before-and-after table before
                       deciding whether to approve the data. ``build`` refuses it.

Matching rules (``enrich``). A name is never compared, and nothing is matched fuzzily.

    Scope: NSE equity rows and US rows. Index rows are never touched.

    NSE row that HAS an ISIN (from the NSE equity master):
      1. match FMP profiles on the ISIN. The classification comes from the ``.NS``
         profile (``<our symbol>.NS`` when it is among them, else the first by name),
         else from a ``.BO`` profile. ``provider_symbols`` records ``fmp`` (the ``.NS``
         symbol) and ``fmp_bse`` (the BSE cross-listing; first by name, others reported)
      2. an FMP ``.NS`` symbol that is not ``<our symbol>.NS`` is reported; ours is kept
      3. with no ISIN match, fall back to exactly ``<symbol>.NS``. If that profile has a
         valid ISIN other than ours it is a CONFLICT: reported, ours kept, nothing taken.
         If it has no valid ISIN, its classification is taken and the match is marked
         as made by symbol
      4. ``isin``, ``name``, ``listing_date``, ``symbol``, ``instrument_id``, ``id_basis``
         and ``asset_type`` are never changed on these rows

    NSE row WITHOUT an ISIN: exactly ``<symbol>.NS``, nothing else. FMP has no Indian
    rename history before 2026-02 and its ``ipoDate`` is unreliable for India, so a dead
    ticker's current profile may belong to a different company. The row receives FMP's
    ISIN and classification only if ALL hold: validity is open-ended, the lake years
    have no gap, the symbol is not an unresolved legacy directory name, FMP's ISIN is
    valid and Indian, and that ISIN is on no other row (before or during this pass).
    A row that fails any of these gets NOTHING from FMP and is counted by reason.

    US row: exactly the FMP symbol, and only when FMP's exchange is NASDAQ, NYSE or
    AMEX. Same conditions (open-ended, no gap, valid ISIN, no collision). The row then
    also receives its venue.

    Our own value always wins: FMP's name and asset type fill an EMPTY field only.

After the pass, ``master_values_replaced`` compares the rows before and after. Any value
the NSE equity master supplied that differs is an error and stops the build.

Standard library only, except that reading a promoted build imports pyarrow lazily.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
import json
from pathlib import Path
from typing import Any

from backtesting.instrument_master import InstrumentMasterError, isin_is_valid
from backtesting.providers.fmp.curators import (
    PROFILE_BULK,
    PROFILES,
    PROFILES_FILE,
    curate_profiles,
)
from backtesting.providers.promote import BUILD_META, list_builds, verify_build
from backtesting.providers.registry import PROMOTABLE_STATES
from backtesting.providers.validate import PASS, IngestView, load_report

PROVIDER = "fmp"
FMP_PROFILE = "fmp_profile"  # the value written into a row's ``sources`` for what FMP supplied
NSE_SUFFIX, BSE_SUFFIX = ".NS", ".BO"
US_EXCHANGES = frozenset({"NASDAQ", "NYSE", "AMEX"})
NSE_EQ, US = "NSE EQ", "US"  # the two slices in scope, as the report names them
# Never changed on a row that already has an ISIN (rule 4); what "replaced" is measured on.
PROTECTED = ("isin", "name", "listing_date", "symbol", "instrument_id", "id_basis", "asset_type")
LIST_CAP = 25  # longer lists are cut in the markdown report; the count is always given


# ── sources ───────────────────────────────────────────────────────────────────
@dataclass(frozen=True)
class PromotedProfiles:
    """A promoted build of ``lake/reference/fmp_profiles``. ``build_id=None`` means the only one."""

    build_id: str | None = None


@dataclass(frozen=True)
class PreviewProfiles:
    """An unapproved quarantine ingest of ``profile_bulk``. Report only; ``build`` refuses it."""

    ingest_date: date


@dataclass(frozen=True)
class Profile:
    """The fields of one FMP profile the matching rules read."""

    fmp_symbol: str
    isin: str | None  # None unless it passes the format and check-digit test
    company_name: str | None
    exchange: str | None
    country: str | None
    sector: str | None
    industry: str | None
    is_etf: bool | None
    is_fund: bool | None
    retrieved_at: datetime
    raw_ref: str


@dataclass(frozen=True)
class LoadedProfiles:
    profiles: tuple[Profile, ...]
    preview: bool
    identity: dict[str, Any]  # part of the instrument master's build id
    record: dict[str, Any]  # what the report and ``_build.json`` say about the source


def require_promoted(source: Any) -> None:
    """``build`` accepts a promoted profiles build and nothing else."""
    if isinstance(source, PreviewProfiles):
        raise InstrumentMasterError(
            "a preview of unapproved quarantine data cannot be built into the lake. Have the ingest's gate "
            "report approved in the registry, promote it, then build with the promoted profiles.")
    if not isinstance(source, PromotedProfiles):
        raise InstrumentMasterError(f"unknown enrichment source {source!r}")


def _profile(row: Mapping[str, Any]) -> Profile:
    isin = row.get("isin")
    return Profile(
        fmp_symbol=row["fmp_symbol"],
        isin=isin if isin and isin_is_valid(isin) else None,
        company_name=row.get("company_name"),
        exchange=row.get("exchange"),
        country=row.get("country"),
        sector=row.get("sector"),
        industry=row.get("industry"),
        is_etf=row.get("is_etf"),
        is_fund=row.get("is_fund"),
        retrieved_at=row["retrieved_at"],
        raw_ref=row["raw_ref"],
    )


def _table_name() -> str:
    return f"{PROFILES.lake}/{PROFILES.table}"


def _load_promoted(data_root: Path, wanted: PromotedProfiles) -> LoadedProfiles:
    name = _table_name()
    builds = list_builds(data_root, PROFILES)
    if not builds:
        raise InstrumentMasterError(
            f"no promoted build of {name} exists. FMP profiles enter the lake only through promote, after a "
            "person approves the ingest. To look before approving, use the report's preview.")
    if wanted.build_id is None:
        if len(builds) > 1:
            raise InstrumentMasterError(f"{len(builds)} builds of {name} exist "
                                        f"({', '.join(b['build_id'] for b in builds)}); say which one")
        meta = builds[0]
    else:
        match = [b for b in builds if b.get("build_id") == wanted.build_id]
        if not match:
            raise InstrumentMasterError(f"no build {wanted.build_id!r} of {name}")
        meta = match[0]
    build_dir = Path(meta["build_dir"])
    problems = verify_build(build_dir)
    if problems:
        raise InstrumentMasterError(f"{build_dir} does not match its own record: {'; '.join(problems[:3])}")
    gate, approval = meta.get("gate"), meta.get("approval")
    if (meta.get("provider"), meta.get("dataset"), meta.get("table")) != (PROVIDER, PROFILE_BULK, PROFILES.table):
        raise InstrumentMasterError(f"{build_dir} is not a build of {PROVIDER} {PROFILE_BULK} into {name}")
    if meta.get("schema_version") != PROFILES.schema_version:
        raise InstrumentMasterError(f"{build_dir}: schema_version {meta.get('schema_version')!r}, this code reads "
                                    f"{PROFILES.schema_version}")
    if (not isinstance(gate, dict) or gate.get("verdict") != PASS or not isinstance(approval, dict)
            or approval.get("trust_state") not in PROMOTABLE_STATES or not approval.get("approved_by")):
        raise InstrumentMasterError(f"{build_dir} carries no passing gate report and human approval in its "
                                    f"{BUILD_META}; it is not used")
    try:
        import pyarrow.parquet as pq
    except ImportError:
        raise InstrumentMasterError("reading the profiles table needs pyarrow, which this interpreter does not "
                                    "have; use the research interpreter") from None
    expected = [c.name for c in PROFILES.all_columns()]
    rows: list[dict[str, Any]] = []
    for item in meta["files"]:
        table = pq.read_table(build_dir / item["path"], partitioning=None)
        if list(table.column_names) != expected:
            raise InstrumentMasterError(f"{build_dir}/{item['path']}: columns differ from the declared schema")
        rows.extend(table.to_pylist())
    return LoadedProfiles(
        profiles=tuple(_profile(r) for r in rows),
        preview=False,
        identity={"kind": "promoted_build", "table": name, "build_id": meta["build_id"]},
        record={"kind": "promoted_build", "preview": False, "provider": PROVIDER, "dataset": PROFILE_BULK,
                "table": name, "build_id": meta["build_id"], "curator_version": meta.get("curator_version"),
                "rows": len(rows), "source_ingest": (meta.get("source") or {}).get("ingest"),
                "gate": gate, "approval": approval},
    )


def _load_preview(data_root: Path, wanted: PreviewProfiles) -> LoadedProfiles:
    from backtesting.providers import fmp  # the catalog and the landing area's name

    ref = f"{fmp.LANDING_REL}/dataset={PROFILE_BULK}/ingest_date={wanted.ingest_date.isoformat()}"
    ingest_dir = Path(data_root) / ref
    if not ingest_dir.is_dir():
        raise InstrumentMasterError(f"no ingest directory {ref} under the data folder; nothing to preview")
    view = IngestView(fmp.load_fmp_catalog()[PROFILE_BULK], ingest_dir, ingest_ref=ref)
    if view.structural_errors():
        raise InstrumentMasterError("the ingest is damaged: "
                                    + "; ".join(f.message for f in view.structural_errors()))
    rows = curate_profiles(view.responses())[PROFILES_FILE]
    loaded = load_report(ingest_dir)
    fingerprint = view.fingerprint()
    return LoadedProfiles(
        profiles=tuple(_profile(r) for r in rows),
        preview=True,
        identity={"kind": "preview_unapproved_ingest", "ingest": ref, "content_fingerprint": fingerprint,
                  "curator_version": PROFILES.version},
        record={"kind": "preview_unapproved_ingest", "preview": True, "provider": PROVIDER,
                "dataset": PROFILE_BULK, "ingest": ref, "content_fingerprint": fingerprint,
                "curator_version": PROFILES.version, "rows": len(rows),
                "gate_report_verdict": loaded[0].get("verdict") if loaded else None,
                "approval": None},
    )


def load_profiles(data_root: Path, source: Any) -> LoadedProfiles:
    """Read the profiles a source names. Writes nothing."""
    if isinstance(source, PromotedProfiles):
        return _load_promoted(Path(data_root), source)
    if isinstance(source, PreviewProfiles):
        return _load_preview(Path(data_root), source)
    raise InstrumentMasterError(f"unknown enrichment source {source!r}")


# ── matching ──────────────────────────────────────────────────────────────────
class _Index:
    """Profiles by exact symbol, and Indian listings (``.NS``, ``.BO``) by valid ISIN."""

    def __init__(self, profiles: Sequence[Profile]):
        self.by_symbol: dict[str, Profile] = {}
        self.indian_by_isin: dict[str, list[Profile]] = {}
        for profile in profiles:
            if profile.fmp_symbol in self.by_symbol:
                raise InstrumentMasterError(f"FMP symbol {profile.fmp_symbol!r} appears twice in the profiles")
            self.by_symbol[profile.fmp_symbol] = profile
            if profile.isin and profile.fmp_symbol.endswith((NSE_SUFFIX, BSE_SUFFIX)):
                self.indian_by_isin.setdefault(profile.isin, []).append(profile)

    def listings(self, isin: str, suffix: str) -> list[str]:
        return sorted(p.fmp_symbol for p in self.indian_by_isin.get(isin, ()) if p.fmp_symbol.endswith(suffix))


@dataclass
class _Tally:
    matched_by_isin: int = 0
    matched_by_symbol: list[str] = field(default_factory=list)
    no_profile_for_identified: int = 0
    conflicts: list[str] = field(default_factory=list)
    symbol_differs: list[str] = field(default_factory=list)
    collisions: list[str] = field(default_factory=list)
    extra_nse: list[str] = field(default_factory=list)
    extra_bse: list[str] = field(default_factory=list)
    filled: dict[str, list[str]] = field(default_factory=lambda: {NSE_EQ: [], US: []})
    not_filled: dict[str, dict[str, int]] = field(default_factory=lambda: {NSE_EQ: {}, US: {}})
    us_unusable: list[str] = field(default_factory=list)
    asset_type_disagreements: list[str] = field(default_factory=list)

    def skip(self, scope: str, reason: str) -> None:
        self.not_filled[scope][reason] = self.not_filled[scope].get(reason, 0) + 1


def scope_of(row: Mapping[str, Any]) -> str | None:
    """Which rule set applies to a row; None for a row enrichment never touches."""
    if row["segment"] == "INDICES" or row["asset_type"] == "INDEX":
        return None
    if (row["market"], row["segment"]) == ("NSE", "EQ"):
        return NSE_EQ
    return US if row["market"] == "US" else None


def _asset_type(profile: Profile) -> str | None:
    if profile.is_etf is None and profile.is_fund is None:
        return None  # FMP did not say; nothing is invented
    return "ETF" if profile.is_etf else "FUND" if profile.is_fund else "EQUITY"


def _classify(row: dict[str, Any], profile: Profile) -> bool:
    """Take FMP's current sector and industry where it gives them."""
    if profile.sector:
        row["sector"] = profile.sector
    if profile.industry:
        row["industry"] = profile.industry
    if not (profile.sector or profile.industry):
        return False
    row["classification_asof"] = profile.retrieved_at.astimezone(UTC).date()
    return True


def _take(row: dict[str, Any], profile: Profile, *, match: str, symbols: Mapping[str, str],
          groups: Sequence[str] = (), previous_id: str | None = None) -> None:
    """Record on the row what it took from one profile, and that it did."""
    row["provider_symbols"] = json.dumps(json.loads(row["provider_symbols"]) | dict(symbols), sort_keys=True)
    took = [*groups, "provider_symbols"]
    if _classify(row, profile):
        took.append("classification")
    sources = json.loads(row["sources"])
    sources.update(dict.fromkeys(took, FMP_PROFILE))
    sources["fmp_match"] = match
    sources["fmp_raw_ref"] = profile.raw_ref
    if previous_id is not None and previous_id != row["instrument_id"]:
        sources["previous_instrument_id"] = previous_id
    row["sources"] = json.dumps(sources, sort_keys=True)


def _enrich_identified(row: dict[str, Any], index: _Index, tally: _Tally) -> None:
    """An NSE row whose ISIN came from the NSE equity master (rules 1-4)."""
    symbol, isin = row["symbol"], row["isin"]
    own = symbol + NSE_SUFFIX
    nse, bse = index.listings(isin, NSE_SUFFIX), index.listings(isin, BSE_SUFFIX)
    same_symbol = index.by_symbol.get(own)
    other_isin = same_symbol.isin if same_symbol is not None and same_symbol.isin != isin else None
    if not nse and not bse:
        if same_symbol is None:
            tally.no_profile_for_identified += 1
        elif other_isin:
            tally.conflicts.append(f"{symbol}: ours {isin}, FMP {own} says {other_isin}; ours kept, nothing taken")
        else:
            _take(row, same_symbol, match="symbol", symbols={"fmp": own})
            tally.matched_by_symbol.append(symbol)
        return
    pick = own if own in nse else nse[0] if nse else None
    symbols = ({"fmp": pick} if pick else {}) | ({"fmp_bse": bse[0]} if bse else {})
    source = index.by_symbol[pick or bse[0]]
    if nse and own not in nse:
        tally.symbol_differs.append(f"{symbol}: FMP lists {isin} as {', '.join(nse)}")
    if other_isin:
        tally.conflicts.append(f"{symbol}: ours {isin}, FMP {own} says {other_isin}; ours kept, nothing taken "
                               f"from {own} (classification from {source.fmp_symbol}, matched by ISIN)")
    if len(nse) > 1:
        tally.extra_nse.append(f"{symbol}: {pick} recorded, also {', '.join(s for s in nse if s != pick)}")
    if len(bse) > 1:
        tally.extra_bse.append(f"{symbol}: {bse[0]} recorded, also {', '.join(bse[1:])}")
    _take(row, source, match="isin", symbols=symbols)
    tally.matched_by_isin += 1


def _why_not(row: Mapping[str, Any], profile: Profile | None, *, indian: bool) -> str | None:
    """The first condition a row without an ISIN fails, or None when it may receive FMP's."""
    if profile is None:
        return "no_fmp_profile"
    if row["valid_to"] is not None:
        return "ended"
    if row["has_year_gap"]:
        return "year_gap"
    if row["symbol_resolution"] == "LEGACY_DIR_UNRESOLVED":
        return "legacy_dir_unresolved"
    if not profile.isin:
        return "fmp_isin_missing_or_invalid"
    if indian and not profile.isin.startswith("IN"):
        return "fmp_isin_not_indian"
    return None


def _candidate(row: Mapping[str, Any], scope: str, index: _Index, tally: _Tally) -> Profile | None:
    """The profile a row without an ISIN may be filled from, or None (counted by reason)."""
    reason: str | None
    if scope == NSE_EQ:
        profile = index.by_symbol.get(row["symbol"] + NSE_SUFFIX)
        reason = _why_not(row, profile, indian=True)
    else:
        profile = index.by_symbol.get(row["symbol"])
        if row["isin"]:
            reason = "row_already_has_isin"
        elif profile is not None and profile.exchange not in US_EXCHANGES:
            reason = f"exchange_not_accepted ({profile.exchange or 'none given'})"
        else:
            reason = _why_not(row, profile, indian=False)
        if reason:
            tally.us_unusable.append(f"{row['symbol']}: {reason}")
    if reason:
        tally.skip(scope, reason.split(" ")[0])
        return None
    return profile


def _fill(row: dict[str, Any], profile: Profile, scope: str, index: _Index, tally: _Tally) -> None:
    """Give a row without an ISIN FMP's ISIN, and with it a new ISIN-based instrument_id."""
    previous_id, isin = row["instrument_id"], profile.isin
    assert isin is not None  # _why_not let it through
    groups = ["isin", "country"]
    symbols = {"fmp": profile.fmp_symbol}
    row["isin"], row["id_basis"] = isin, "ISIN"
    if scope == US:
        row["venue"] = profile.exchange
        row["country"] = profile.country or isin[:2]
        groups.append("venue")
    else:
        row["country"] = isin[:2]
        bse = index.listings(isin, BSE_SUFFIX)
        if bse:
            symbols["fmp_bse"] = bse[0]
        if len(bse) > 1:
            tally.extra_bse.append(f"{row['symbol']}: {bse[0]} recorded, also {', '.join(bse[1:])}")
    row["instrument_id"] = f"{isin}@{row['venue']}"
    if not row["name"] and profile.company_name:
        row["name"] = profile.company_name
        groups.append("name")
    kind = _asset_type(profile)
    if not row["asset_type"]:
        if kind:
            row["asset_type"] = kind
            groups.append("asset_type")
    elif kind and kind != row["asset_type"]:
        tally.asset_type_disagreements.append(f"{row['symbol']}: ours {row['asset_type']}, FMP {kind}; ours kept")
    _take(row, profile, match="symbol", symbols=symbols, groups=groups, previous_id=previous_id)
    tally.filled[scope].append(row["symbol"])


def master_values_replaced(before: Sequence[Mapping[str, Any]], after: Sequence[Mapping[str, Any]]) -> list[str]:
    """Every value the NSE equity master supplied that is different after enrichment.

    Computed from the rows themselves, not from what the matching code believes it did.
    On a row whose ISIN came from the master, none of the protected fields may differ at
    all. On a master row without an ISIN (its ISIN failed the check digit), an empty
    field may be filled — and the id then follows the ISIN — but a present value may not change.
    """
    found = []
    for old, new in zip(before, after, strict=True):
        if json.loads(old["sources"]).get("identity") != "nse_equity_master":
            continue
        for name in PROTECTED:
            if old[name] == new[name]:
                continue
            if old["isin"] or (old[name] is not None and name not in ("instrument_id", "id_basis")):
                found.append(f"{old['market']}/{old['segment']}/{old['symbol']}: {name} "
                             f"{old[name]!r} -> {new[name]!r}")
    return found


def enrich(rows: Sequence[Mapping[str, Any]], profiles: Sequence[Profile]) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Apply the matching rules. Returns new rows (the input is not modified) and the
    enrichment section of the coverage report. Raises if a master value was replaced."""
    index = _Index(profiles)
    out = [dict(r) for r in rows]
    tally = _Tally()
    claims: dict[str, list[tuple[int, str, Profile]]] = {}
    for number, row in enumerate(out):
        scope = scope_of(row)
        if scope == NSE_EQ and row["isin"]:
            _enrich_identified(row, index, tally)
        elif scope is not None:
            profile = _candidate(row, scope, index, tally)
            if profile is not None and profile.isin:
                claims.setdefault(profile.isin, []).append((number, scope, profile))
    # An ISIN is given to a row only when no row holds it and exactly one row asks for it.
    held = {r["isin"]: r for r in rows if r["isin"]}
    for isin in sorted(claims):
        wanted = claims[isin]
        if isin in held or len(wanted) > 1:
            asking = ", ".join(f"{out[n]['market']}:{out[n]['symbol']} (FMP {p.fmp_symbol})" for n, _, p in wanted)
            holder = f"already on {held[isin]['market']}:{held[isin]['symbol']}" if isin in held else "on no row yet"
            tally.collisions.append(f"{isin}: wanted by {asking}; {holder}; no row changed")
            for number, scope, _ in wanted:
                tally.skip(scope, "isin_collision")
                if scope == US:
                    tally.us_unusable.append(f"{out[number]['symbol']}: isin_collision")
            continue
        number, scope, profile = wanted[0]
        _fill(out[number], profile, scope, index, tally)

    for old, new in zip(rows, out, strict=True):
        if scope_of(old) is None and dict(old) != new:
            raise InstrumentMasterError(f"enrichment changed {old['market']}/{old['segment']}/{old['symbol']}, "
                                        "a row outside its scope")
    replaced = master_values_replaced(rows, out)
    if replaced:
        raise InstrumentMasterError(
            f"enrichment replaced {len(replaced)} value(s) that came from the NSE equity master, which is never "
            f"allowed: {'; '.join(replaced[:5])}. Nothing was written.")
    return out, _section(rows, out, profiles, tally, len(replaced))


# ── report ────────────────────────────────────────────────────────────────────
def _section(before: Sequence[Mapping[str, Any]], after: Sequence[Mapping[str, Any]],
             profiles: Sequence[Profile], tally: _Tally, replaced: int) -> dict[str, Any]:
    isin_coverage, classified = {}, {}
    for scope in (NSE_EQ, US):
        old = [r for r in before if scope_of(r) == scope]
        new = [r for r in after if scope_of(r) == scope]
        isin_coverage[scope] = {"rows": len(new), "with_isin_before": sum(1 for r in old if r["isin"]),
                                "with_isin_after": sum(1 for r in new if r["isin"]),
                                "received_isin": len(tally.filled[scope])}
        classified[scope] = sum(1 for r in new if r["sector"] or r["industry"])
    return {
        "profiles": {
            "rows": len(profiles),
            "with_valid_isin": sum(1 for p in profiles if p.isin),
            "nse_symbols": sum(1 for p in profiles if p.fmp_symbol.endswith(NSE_SUFFIX)),
            "bse_symbols": sum(1 for p in profiles if p.fmp_symbol.endswith(BSE_SUFFIX)),
        },
        "isin_coverage": isin_coverage,
        "rows_received_isin": sorted(f"{scope}: {s}" for scope, names in tally.filled.items() for s in names),
        "rows_with_classification": classified,
        "nse_rows_with_isin": {
            "matched_by_isin": tally.matched_by_isin,
            "matched_by_symbol": sorted(tally.matched_by_symbol),
            "no_fmp_profile": tally.no_profile_for_identified,
        },
        "bse_cross_listings": sum(1 for r in after if "fmp_bse" in json.loads(r["provider_symbols"])),
        "conflicts": sorted(tally.conflicts),
        "symbol_differs": sorted(tally.symbol_differs),
        "isin_collisions": sorted(tally.collisions),
        "not_filled": {scope: dict(sorted(reasons.items())) for scope, reasons in tally.not_filled.items()},
        "us_without_usable_fmp_match": sorted(tally.us_unusable),
        "asset_type_disagreements": sorted(tally.asset_type_disagreements),
        "other_fmp_symbols_for_one_isin": {"nse": sorted(tally.extra_nse), "bse": sorted(tally.extra_bse)},
        "master_values_replaced": replaced,
    }


def describe_source(source: Mapping[str, Any]) -> str:
    """One line naming where the profiles came from."""
    if source.get("preview"):
        verdict = source.get("gate_report_verdict") or "none on disk"
        return (f"PREVIEW of unapproved quarantine ingest `{source['ingest']}` ({source['rows']:,} profiles; "
                f"gate report: {verdict}; approval: none)")
    approval = source.get("approval") or {}
    return (f"promoted build `{source['build_id']}` of `{source['table']}` ({source['rows']:,} profiles; "
            f"{approval.get('trust_state')}, approved by {approval.get('approved_by')} on "
            f"{approval.get('approved_on')}; backtest-eligible: "
            f"{'yes' if approval.get('backtest_eligible') else 'no'})")


def _listed(items: Sequence[str]) -> list[str]:
    lines = [f"  - {item}" for item in items[:LIST_CAP]]
    if len(items) > LIST_CAP:
        lines.append(f"  - … {len(items) - LIST_CAP:,} more not shown ({len(items):,} in all)")
    return lines


def _share(part: int, whole: int) -> str:
    return f"{part:,} ({100 * part / whole:.1f}%)" if whole else f"{part:,}"


def render_section(section: Mapping[str, Any]) -> list[str]:
    """The enrichment part of the coverage report, as markdown lines."""
    source = section["source"]
    lines = ["## FMP enrichment (story E12-S1)", ""]
    if source.get("preview"):
        lines += ["> **PREVIEW — nothing was built.** These figures come from FMP data that is still in "
                  "quarantine and has NOT been approved. They show what enrichment would do, so that the "
                  "approval can be decided with the result in view. `build` refuses this source.", ""]
    profiles = section["profiles"]
    lines += [
        f"Source: {describe_source(source)}.",
        "",
        f"Profiles read: {profiles['rows']:,} ({profiles['with_valid_isin']:,} with a valid ISIN; "
        f"{profiles['nse_symbols']:,} `.NS`, {profiles['bse_symbols']:,} `.BO`).",
        "",
        "| Slice | Rows | With ISIN before | With ISIN after | Received an ISIN | With sector or industry |",
        "|---|---|---|---|---|---|",
    ]
    for scope, slot in section["isin_coverage"].items():
        whole = slot["rows"]
        lines.append(f"| {scope} | {whole:,} | {_share(slot['with_isin_before'], whole)} | "
                     f"{_share(slot['with_isin_after'], whole)} | {slot['received_isin']:,} | "
                     f"{_share(section['rows_with_classification'][scope], whole)} |")
    identified = section["nse_rows_with_isin"]
    lines += [
        "",
        f"- **Values from the NSE master replaced by FMP: {section['master_values_replaced']}** "
        "(computed by comparing every row before and after; anything but 0 stops the build).",
        f"- NSE rows that already had an ISIN: {identified['matched_by_isin']:,} matched to FMP by ISIN, "
        f"{len(identified['matched_by_symbol']):,} by exact symbol (FMP gave no ISIN to compare), "
        f"{identified['no_fmp_profile']:,} with no FMP profile.",
        f"- BSE cross-listings recorded (`provider_symbols.fmp_bse`): {section['bse_cross_listings']:,}.",
        f"- Conflicts — our ISIN against FMP's for the same symbol: {len(section['conflicts']):,}. "
        "Ours is kept in every case.",
        *_listed(section["conflicts"]),
        f"- FMP's `.NS` symbol differs from ours for the same ISIN: {len(section['symbol_differs']):,}. "
        "Our symbol is kept; the classification is still taken.",
        *_listed(section["symbol_differs"]),
        f"- ISIN collisions (an ISIN FMP offers for a row is already on another row, or two rows ask for the "
        f"same one): {len(section['isin_collisions']):,}. No row is changed by these.",
        *_listed(section["isin_collisions"]),
    ]
    for scope, label in ((NSE_EQ, "NSE equity rows without an ISIN that were NOT filled"),
                         (US, "US rows that were NOT filled")):
        reasons = section["not_filled"][scope]
        lines.append(f"- {label}: {sum(reasons.values()):,}"
                     + (" — " + ", ".join(f"{k}: {v:,}" for k, v in reasons.items()) if reasons else "") + ".")
    unusable = section["us_without_usable_fmp_match"]
    lines += [
        f"- US symbols with no usable FMP match: {len(unusable):,}.",
        *_listed(unusable),
        f"- Asset type where ours and FMP's disagree (ours kept): {len(section['asset_type_disagreements']):,}.",
        *_listed(section["asset_type_disagreements"]),
    ]
    extra = section["other_fmp_symbols_for_one_isin"]
    lines += [
        f"- One ISIN under several FMP symbols — rows with more than one `.NS` symbol: {len(extra['nse']):,}; "
        f"with more than one `.BO` symbol: {len(extra['bse']):,}. One symbol is recorded per row (ours when "
        "it is among them, else the first by name); the others are kept in the report data.",
        "",
        "Reasons a row was not filled: `no_fmp_profile` — FMP has no profile under exactly that symbol; "
        "`ended` — the symbol is absent from the lake's latest year, so FMP's current profile may be another "
        "company's; `year_gap` — the lake years are not contiguous (possible ticker reuse); "
        "`legacy_dir_unresolved` — the symbol itself is unconfirmed; `fmp_isin_missing_or_invalid`; "
        "`fmp_isin_not_indian`; `exchange_not_accepted` — a US symbol FMP places outside NASDAQ, NYSE and "
        "AMEX; `isin_collision`.",
        "",
    ]
    return lines
