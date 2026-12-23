"""US extension of the instrument master (story E12-S2, ADR-049).

The master built in E08-S1/E12-S1 has 97 US rows: the symbols our own US lake holds. A
survivorship-free US universe (E15-S3) needs a row for every S&P 500 member, past and
present, and a ticker that two companies held must give two rows with dates. This module
builds that as a NEW build on top of an existing one:

    base build (schema 1, unchanged rows)  +  FMP reference evidence  ->  new build (schema 2)

Every base row is copied as it is (only its ``schema_version`` value becomes 2); the build
stops if any other value of a base row would differ. Rows are only ADDED, and only for US
symbols. The base build stays on disk untouched; the new build has its own id.

Evidence read (each one build of a curated table under the same data root, verified
against its own record; ``ReferenceSources`` names them):

    lake/reference/fmp_profiles          current holder of each FMP symbol (E12-S1)
    lake/reference/fmp_delisted          delisted listings with IPO and delisting dates
    lake/reference/fmp_symbol_changes    dated renames
    lake/reference/index_membership/dataset=sp500_constituent_history   which tickers to cover
    lake/reference/fmp_sp500_current     today's constituents (tickers renamed since the log)

A build of one of these is used only if it carries a passing gate report and a person's
approval (what ``promote`` writes). ``allow_unapproved=True`` also accepts PREVIEW builds
staged from quarantine data with ``stage_preview_build``; that is refused for the
repository's real data folder, and a build made from them is marked ``preview`` throughout.

Universe: every raw ticker in the membership table, every ticker in the current constituent
list (``lake/reference/fmp_sp500_current``: renamed members such as BNY appear there only),
plus every US row of the base build.

Holders of one ticker S (a name is never compared; nothing is matched fuzzily):

    past holder      one per delisted record of S: valid_from = its IPO date (when it is not
                     after the delisting), valid_to = its delisting date
    current holder   the FMP profile of S, still trading: valid_from = the latest of its IPO
                     date, the last rename INTO S and the last rename OUT OF S (whoever held S
                     before a rename out of it, the current holder came after), when any is
                     known; valid_to open. A rename bound can be too strict (FMP records
                     when-issued renames such as CASY -> CASYV); too strict means unmapped,
                     never mapped to the wrong company
    inactive profile a profile no longer trading that matches no delisted record: valid_from as
                     above without the rename-out bound; valid_to = the day before the first
                     rename out of S after that start, else open
    merged           an inactive profile (``is_actively_trading`` false) whose IPO date equals
                     exactly one delisted record's IPO date is that record: one row with the
                     profile's ISIN and the record's dates
    membership only  no profile, no delisted record: one row with no dates (the pre-2020
                     leavers FMP does not list; counted in the report, never guessed)

Reuse is CLEAN when the current holder's start is known and later than every past
holder's delisting, and past holders do not overlap. Otherwise the ticker is listed as
AMBIGUOUS with its reason. Dates stay as the evidence gives them; the resolver then
refuses to choose on a date two rows cover (``instrument_resolver.py``).

Identity of a row:
    * ``<ISIN>@<exchange>`` only for a current or merged holder whose FMP ISIN is valid, whose
      exchange is NASDAQ, NYSE or AMEX, whose ISIN no base row holds, and whose identity is
      not in doubt. When several new rows ask for one ISIN (a company under its old and its
      new ticker, e.g. ABC and COR), the one current listing takes it and the others keep
      SYMBOL ids (``sources.same_isin_as``); with no single current listing, all keep SYMBOL
      ids. In doubt (SYMBOL basis, listed in the report): an inactive profile that matches no
      delisted record while such records exist, and an active profile with the same IPO date
      as a delisted record of its ticker
    * every other row: ``US:<symbol>@<valid_from>`` / ``@to-<valid_to>`` / ``@undated``
    * ``validity_precision`` = DAY when a date came from evidence (the resolver enforces it),
      NONE when there is no date at all
    * a base (lake) ticker never gets a second current-holder row; a delisted record of it is
      added only when it ends before the lake row's first year, else reported and left out

Standard library only, except that reading and writing Parquet import pyarrow lazily.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
import hashlib
import json
from pathlib import Path
import re
from typing import Any

from backtesting import instrument_master as im
from backtesting.instrument_master import InstrumentMasterError, isin_is_valid
from backtesting.providers.fmp import curators_reference as cr
from backtesting.providers.fmp.curators import PROFILES
from backtesting.providers.promote import (
    BUILD_META,
    Column,
    Curator,
    build_id_for,
    check_row,
    commit_build,
    existing_build,
    verify_build,
    write_parquet_files,
)
from backtesting.providers.registry import PROMOTABLE_STATES, PromotionRefused
from backtesting.providers.validate import PASS

EXTENSION_VERSION = "1"
US_EXCHANGES = frozenset({"NASDAQ", "NYSE", "AMEX"})
DAY, NONE = "DAY", "NONE"
LIST_CAP = 25
_DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")


# ── reference builds ──────────────────────────────────────────────────────────
@dataclass(frozen=True)
class RefTable:
    name: str
    lake: str
    table: str
    columns: tuple[Column, ...]
    dataset: str


REF_TABLES = {
    "profiles": RefTable("profiles", PROFILES.lake, PROFILES.table, PROFILES.all_columns(), PROFILES.dataset),
    "delisted": RefTable("delisted", cr.LAKE, cr.DELISTED_TABLE, cr.DELISTED_CURATOR.all_columns(), cr.DELISTED),
    "symbol_changes": RefTable("symbol_changes", cr.LAKE, cr.SYMBOL_CHANGES_TABLE,
                               cr.SYMBOL_CHANGES_CURATOR.all_columns(), cr.SYMBOL_CHANGES),
    "membership": RefTable("membership", cr.LAKE, cr.MEMBERSHIP_TABLE,
                           (*cr.INDEX_MEMBERSHIP.all_columns(),), cr.SP500_HISTORY),
    "current": RefTable("current", cr.LAKE, cr.SP500_CURRENT_TABLE, cr.SP500_CURRENT_CURATOR.all_columns(),
                        cr.SP500_CURRENT),
}


@dataclass(frozen=True)
class ReferenceSources:
    """Which build of each evidence table to read. ``None`` = the only build there is."""

    profiles: str | None = None
    delisted: str | None = None
    symbol_changes: str | None = None
    membership: str | None = None
    current: str | None = None
    allow_unapproved: bool = False  # accept PREVIEW builds staged from quarantine data (never the real lake)


@dataclass
class References:
    rows: dict[str, list[dict[str, Any]]]
    records: dict[str, dict[str, Any]]
    preview: bool


def list_table_builds(data_root: Path, lake: str, table: str) -> list[dict[str, Any]]:
    root = Path(data_root) / lake / table
    out = []
    for path in sorted(root.glob("build=*")) if root.is_dir() else []:
        try:
            out.append(json.loads((path / BUILD_META).read_text(encoding="utf-8")) | {"build_dir": str(path)})
        except (OSError, ValueError):
            continue
    return sorted(out, key=lambda b: (b.get("created_utc", ""), b.get("build_id", "")))


def _approved(meta: Mapping[str, Any]) -> bool:
    gate, approval = meta.get("gate"), meta.get("approval")
    return (isinstance(gate, dict) and gate.get("verdict") == PASS and isinstance(approval, dict)
            and approval.get("trust_state") in PROMOTABLE_STATES and bool(approval.get("approved_by")))


def load_table(data_root: Path, ref: RefTable, build_id: str | None, *, allow_unapproved: bool
               ) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Rows and a record of one verified build of an evidence table."""
    name = f"{ref.lake}/{ref.table}"
    builds = list_table_builds(data_root, ref.lake, ref.table)
    if build_id is not None:
        builds = [b for b in builds if b.get("build_id") == build_id]
    if not builds:
        raise InstrumentMasterError(f"no build {build_id or ''} of {name} under {data_root}".replace("  ", " "))
    if len(builds) > 1:
        raise InstrumentMasterError(f"{len(builds)} builds of {name} exist "
                                    f"({', '.join(b['build_id'] for b in builds)}); say which one")
    meta = builds[0]
    build_dir = Path(meta["build_dir"])
    problems = verify_build(build_dir)
    if problems:
        raise InstrumentMasterError(f"{build_dir} does not match its own record: {'; '.join(problems[:3])}")
    if (meta.get("dataset"), meta.get("table")) != (ref.dataset, ref.table):
        raise InstrumentMasterError(f"{build_dir} is not a build of {ref.dataset} into {name}")
    preview = bool(meta.get("preview"))
    if not _approved(meta):
        if not (preview and allow_unapproved):
            raise InstrumentMasterError(f"{build_dir} carries no passing gate report and human approval; it is not "
                                        "used" + ("" if preview else " (and it is not a staged preview either)"))
    elif preview:
        raise InstrumentMasterError(f"{build_dir} says it is a preview and also carries an approval; refused")
    try:
        import pyarrow.parquet as pq
    except ImportError:
        raise InstrumentMasterError("reading reference builds needs pyarrow; use the research interpreter") from None
    expected = [c.name for c in ref.columns]
    rows: list[dict[str, Any]] = []
    for item in meta["files"]:
        table = pq.read_table(build_dir / item["path"], partitioning=None)
        if list(table.column_names) != expected:
            raise InstrumentMasterError(f"{build_dir}/{item['path']}: columns differ from the declared schema")
        rows.extend(table.to_pylist())
    record = {"table": name, "build_id": meta["build_id"], "dataset": ref.dataset,
              "curator_version": meta.get("curator_version"), "rows": len(rows), "preview": preview,
              "source_ingest": (meta.get("source") or {}).get("ingest"),
              "gate_verdict": (meta.get("gate") or {}).get("verdict"), "approval": meta.get("approval")}
    return rows, record


def load_references(data_root: Path, sources: ReferenceSources) -> References:
    rows, records, preview = {}, {}, False
    for key, ref in REF_TABLES.items():
        rows[key], records[key] = load_table(data_root, ref, getattr(sources, key),
                                             allow_unapproved=sources.allow_unapproved)
        preview = preview or records[key]["preview"]
    return References(rows, records, preview)


# ── holders of one ticker ─────────────────────────────────────────────────────
@dataclass
class Holder:
    kind: str  # current | inactive_profile | merged | past | membership_only
    valid_from: date | None
    valid_to: date | None
    profile: Mapping[str, Any] | None = None
    delisted: Mapping[str, Any] | None = None
    evidence: dict[str, str] = field(default_factory=dict)


@dataclass
class Ticker:
    symbol: str
    holders: list[Holder]
    reuse: str  # none | clean | ambiguous
    reasons: list[str]
    identity_in_doubt: bool = False


def _overlap(a: Holder, b: Holder) -> bool:
    lo = lambda h: h.valid_from or date.min  # noqa: E731
    hi = lambda h: h.valid_to or date.max  # noqa: E731
    return lo(a) <= hi(b) and lo(b) <= hi(a)


def ticker_holders(symbol: str, profile: Mapping[str, Any] | None, delisted: Sequence[Mapping[str, Any]],
                   renamed_in: Sequence[date], renamed_out: Sequence[date], *, as_of: date) -> Ticker:
    """The holders of one ticker and whether their reuse is clean (rules in the module docstring)."""
    pasts = sorted(delisted, key=lambda d: d["delisted_date"])
    reasons: list[str] = []
    merged = None
    if profile is not None and profile.get("is_actively_trading") is False and profile.get("ipo_date"):
        same = [d for d in pasts if d.get("ipo_date") == profile["ipo_date"]]
        if len(same) == 1:
            merged = same[0]
            pasts = [d for d in pasts if d is not merged]
    holders: list[Holder] = []
    for d in pasts:
        start = d["ipo_date"] if d.get("ipo_date") and d["ipo_date"] <= d["delisted_date"] else None
        holders.append(Holder("past", start, d["delisted_date"], delisted=d, evidence={
            "valid_from": "fmp_delisted.ipo_date" if start else "unknown",
            "valid_to": "fmp_delisted.delisted_date"}))
        if d["delisted_date"] > as_of:
            reasons.append(f"delisting date {d['delisted_date']} is after the data was retrieved ({as_of})")
    if merged is not None:
        start = merged["ipo_date"] if merged["ipo_date"] <= merged["delisted_date"] else None
        holders.append(Holder("merged", start, merged["delisted_date"], profile=profile, delisted=merged, evidence={
            "valid_from": "fmp_delisted.ipo_date" if start else "unknown",
            "valid_to": "fmp_delisted.delisted_date",
            "merge": "inactive profile with the same IPO date as the delisted record"}))
    elif profile is not None:
        active = profile.get("is_actively_trading") is not False
        starts = []
        if profile.get("ipo_date"):
            starts.append((profile["ipo_date"], "fmp_profile.ipo_date"))
        into = [d for d in renamed_in if d <= as_of]
        if into:
            starts.append((max(into), "fmp_symbol_changes.new_symbol"))
        away = [d for d in renamed_out if d <= as_of]
        if active and away:  # whoever held the ticker before a rename out of it, the current holder came after
            starts.append((max(away), "fmp_symbol_changes.old_symbol"))
        start, label = max(starts) if starts else (None, "unknown")
        end, end_label = None, "open"
        if not active:  # an inactive profile's tenure ends at a rename out of the ticker after its start
            later = [d for d in away if start is None or d > start]
            if later:
                end, end_label = min(later) - timedelta(days=1), "fmp_symbol_changes.old_symbol"
        holders.append(Holder("current" if active else "inactive_profile", start, end, profile=profile,
                              evidence={"valid_from": label, "valid_to": end_label}))
    if not holders:
        holders.append(Holder("membership_only", None, None, evidence={"valid_from": "unknown", "valid_to": "unknown"}))

    doubt = False
    past_rows = [h for h in holders if h.kind == "past"]
    for i, a in enumerate(past_rows):
        if any(_overlap(a, b) for b in past_rows[i + 1:]):
            reasons.append("two delisted records of the ticker overlap in time")
            break
    holder = next((h for h in holders if h.kind in ("current", "inactive_profile")), None)
    if holder is not None and past_rows:
        last_end = max(h.valid_to for h in past_rows if h.valid_to)
        if holder.valid_from is None:
            reasons.append("current holder's start is unknown and the ticker has a delisted holder")
        elif holder.valid_from <= last_end:
            reasons.append(f"current holder's start {holder.valid_from} is not after the last delisting {last_end}")
        if holder.kind == "inactive_profile":
            doubt = True
            reasons.append("inactive profile matches no delisted record of its ticker by IPO date")
        elif profile is not None and profile.get("ipo_date") and any(
                d.get("ipo_date") == profile["ipo_date"] for d in pasts):
            doubt = True
            reasons.append("active profile has the same IPO date as a delisted record of its ticker")
    reuse = "none" if len(holders) == 1 else "ambiguous" if reasons else "clean"
    if len(holders) == 1 and reasons:
        reuse = "ambiguous"
    return Ticker(symbol, holders, reuse, sorted(set(reasons)), doubt)


# ── rows ──────────────────────────────────────────────────────────────────────
def _asset_type(profile: Mapping[str, Any]) -> str | None:
    if profile.get("is_etf") is None and profile.get("is_fund") is None:
        return None
    return "ETF" if profile.get("is_etf") else "FUND" if profile.get("is_fund") else "EQUITY"


def _symbol_id(symbol: str, holder: Holder) -> str:
    if holder.valid_from is not None:
        return f"US:{symbol}@{holder.valid_from.isoformat()}"
    if holder.valid_to is not None:
        return f"US:{symbol}@to-{holder.valid_to.isoformat()}"
    return f"US:{symbol}@undated"


def _row(ticker: Ticker, holder: Holder, *, member: bool) -> dict[str, Any]:
    profile, delisted = holder.profile, holder.delisted
    venue_from = (profile or {}).get("exchange") if holder.kind != "past" else (delisted or {}).get("exchange")
    venue = venue_from if venue_from in US_EXCHANGES else "US"
    identity = {"current": "fmp_profile", "inactive_profile": "fmp_profile", "merged": "fmp_profile+fmp_delisted",
                "past": "fmp_delisted", "membership_only": "sp500_membership"}[holder.kind]
    sources: dict[str, Any] = {"identity": identity, "holder": holder.kind, "ticker_reuse": ticker.reuse,
                               "validity_from": holder.evidence.get("valid_from"),
                               "validity_to": holder.evidence.get("valid_to"), "added_by": "us_extension",
                               "currency": "market_default"}
    if holder.evidence.get("merge"):
        sources["merge"] = holder.evidence["merge"]
    if ticker.reasons:
        sources["ambiguity"] = "; ".join(ticker.reasons)
    if member:
        sources["sp500_member"] = True
    if profile is not None:
        sources["fmp_raw_ref"] = profile["raw_ref"]
    if delisted is not None:
        sources["fmp_delisted_raw_ref"] = delisted["raw_ref"]
    classified = profile is not None and holder.kind != "past" and bool(profile.get("sector") or profile.get("industry"))
    if classified:
        sources["classification"] = "fmp_profile"
    listing = (delisted or {}).get("ipo_date") if holder.kind in ("past", "merged") else (profile or {}).get("ipo_date")
    if listing:
        sources["listing_date"] = "fmp_delisted" if holder.kind in ("past", "merged") else "fmp_profile"
    name = (profile or {}).get("company_name") if holder.kind != "past" else (delisted or {}).get("company_name")
    return {
        "instrument_id": _symbol_id(ticker.symbol, holder),  # an ISIN id is given later, after collisions
        "id_basis": "SYMBOL",
        "isin": None,
        "venue": venue,
        "market": "US",
        "segment": "EQ",
        "symbol": ticker.symbol,
        "symbol_resolution": "EXACT",
        "valid_from": holder.valid_from,
        "valid_to": holder.valid_to,
        "validity_precision": DAY if (holder.valid_from or holder.valid_to) else NONE,
        "first_lake_year": None,
        "last_lake_year": None,
        "has_year_gap": None,
        "name": name,
        "asset_type": _asset_type(profile) if profile is not None and holder.kind != "past" else None,
        "currency": ((profile or {}).get("currency") if holder.kind != "past" else None) or "USD",
        "country": None,
        "sector": profile.get("sector") if classified and profile else None,
        "industry": profile.get("industry") if classified and profile else None,
        "classification_asof": profile["retrieved_at"].astimezone(UTC).date() if classified and profile else None,
        "listing_date": listing,
        "delisting_date": holder.valid_to if holder.kind in ("past", "merged") else None,
        "provider_symbols": json.dumps({"fmp": ticker.symbol}, sort_keys=True),
        "sources": json.dumps(sources, sort_keys=True),
        "lake_dirs": "{}",
        "schema_version": im.US_EXTENSION_SCHEMA_VERSION,
    }


def _isin_claim(ticker: Ticker, holder: Holder, row: Mapping[str, Any]) -> str | None:
    """The ISIN a row may take, before collisions are checked; None when it may take none."""
    profile = holder.profile
    if profile is None or holder.kind not in ("current", "merged") or ticker.identity_in_doubt:
        return None
    isin = profile.get("isin")
    if not isin or not isin_is_valid(isin) or row["venue"] not in US_EXCHANGES:
        return None
    return isin


def extend(base_rows: Sequence[Mapping[str, Any]], refs: References) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Base rows (copied, ``schema_version`` 2) plus the new US rows, and the report section."""
    profiles = {p["fmp_symbol"]: p for p in refs.rows["profiles"]}
    delisted: dict[str, list[Mapping[str, Any]]] = {}
    for d in refs.rows["delisted"]:
        delisted.setdefault(d["fmp_symbol"], []).append(d)
    renamed_in: dict[str, list[date]] = {}
    renamed_out: dict[str, list[date]] = {}
    for c in refs.rows["symbol_changes"]:
        renamed_in.setdefault(c["new_symbol"], []).append(c["change_date"])
        renamed_out.setdefault(c["old_symbol"], []).append(c["change_date"])
    members = {m["member_symbol_raw"] for m in refs.rows["membership"]}
    current_members = {c["fmp_symbol"] for c in refs.rows["current"]}
    stamps = [r["retrieved_at"] for key in ("profiles", "membership") for r in refs.rows[key]]
    as_of = max(stamps).astimezone(UTC).date() if stamps else date.today()

    out = [dict(r) | {"schema_version": im.US_EXTENSION_SCHEMA_VERSION} for r in base_rows]
    base_us = {r["symbol"]: r for r in base_rows if r["market"] == "US"}
    universe = sorted(members | current_members | set(base_us))
    held_ids = {r["instrument_id"] for r in out}
    tickers: list[Ticker] = []
    added: list[tuple[Ticker, Holder, dict[str, Any]]] = []
    lake_overlaps: list[str] = []
    base_renamed: list[str] = []
    for symbol in universe:
        ticker = ticker_holders(symbol, profiles.get(symbol), delisted.get(symbol, ()), renamed_in.get(symbol, ()),
                                renamed_out.get(symbol, ()), as_of=as_of)
        tickers.append(ticker)
        if symbol in base_us:
            lake_from = base_us[symbol]["valid_from"]
            moved = sorted(d for d in (*renamed_in.get(symbol, ()), *renamed_out.get(symbol, ()))
                           if lake_from is not None and lake_from < d <= as_of)
            if moved:
                base_renamed.append(f"{symbol}: lake row valid from {lake_from}, ticker changed hands on "
                                    f"{', '.join(d.isoformat() for d in moved)}")
            for holder in ticker.holders:
                if holder.kind != "past":
                    continue  # the lake row is this ticker's current holder; its identity is kept
                if lake_from is not None and holder.valid_to is not None and holder.valid_to < lake_from:
                    added.append((ticker, holder, _row(ticker, holder, member=symbol in members)))
                else:
                    lake_overlaps.append(f"{symbol}: delisted {holder.valid_to} (FMP record) falls inside our lake "
                                         f"years from {lake_from}; not added, the lake row is kept")
            continue
        for holder in ticker.holders:
            added.append((ticker, holder, _row(ticker, holder, member=symbol in members)))

    # An ISIN id only when exactly one new row asks for that ISIN@venue and no row holds it.
    claims: dict[str, list[int]] = {}
    for number, (ticker, holder, row) in enumerate(added):
        isin = _isin_claim(ticker, holder, row)
        if isin:
            claims.setdefault(f"{isin}@{row['venue']}", []).append(number)
    collisions = []
    for ident, numbers in sorted(claims.items()):
        current = [n for n in numbers if added[n][1].kind == "current"]
        who = ", ".join(f"{added[n][2]['symbol']} ({added[n][1].kind})" for n in numbers)
        if ident in held_ids or (len(numbers) > 1 and len(current) != 1):
            collisions.append(f"{ident}: asked for by {who}" + ("; already held by a base row" if ident in held_ids
                                                                 else "") + "; SYMBOL ids kept")
            continue
        if len(numbers) > 1:  # one ISIN under an old and a new ticker (a rename): the trading listing takes it
            winner = current[0]
            collisions.append(f"{ident}: asked for by {who}; the current listing "
                              f"{added[winner][2]['symbol']} takes it, the others keep SYMBOL ids")
            for n in numbers:
                if n != winner:
                    loser = added[n][2]
                    loser["sources"] = json.dumps(json.loads(loser["sources"]) | {"same_isin_as": ident},
                                                  sort_keys=True)
            numbers = [winner]
        ticker, holder, row = added[numbers[0]]
        isin = ident.split("@")[0]
        sources = json.loads(row["sources"]) | {"isin": "fmp_profile", "country": "fmp_profile"}
        row.update({"instrument_id": ident, "id_basis": "ISIN", "isin": isin,
                    "country": (holder.profile or {}).get("country") or isin[:2],
                    "sources": json.dumps(sources, sort_keys=True)})
    seen: dict[str, str] = {r["instrument_id"]: f"base {r['market']}/{r['symbol']}" for r in out}
    columns = {c.name: c for c in im.COLUMNS_V2}
    for _, _, row in added:
        where = f"US/{row['symbol']} ({row['instrument_id']})"
        check_row(columns, row, where)
        if row["instrument_id"] in seen:
            raise InstrumentMasterError(f"duplicate key: instrument_id {row['instrument_id']} for both "
                                        f"{seen[row['instrument_id']]} and {where}")
        seen[row["instrument_id"]] = where
    for row in out:
        check_row(columns, row, f"{row['market']}/{row['segment']}/{row['symbol']}")
    changed = base_values_changed(base_rows, out)
    if changed:
        raise InstrumentMasterError(f"the extension changed {len(changed)} base value(s): {'; '.join(changed[:5])}")
    new_rows = [row for _, _, row in added]
    rows = out + sorted(new_rows, key=lambda r: (r["symbol"], r["valid_from"] or date.min, r["instrument_id"]))
    section = _section(tickers, new_rows, base_us, members, current_members, profiles, delisted, collisions,
                       lake_overlaps, as_of)
    section["base_rows_renamed_inside_lake_years"] = base_renamed
    section["base_us_rows_without_fmp_symbol"] = sorted(
        s for s, r in base_us.items() if "fmp" not in json.loads(r["provider_symbols"] or "{}"))
    return rows, section


def base_values_changed(before: Sequence[Mapping[str, Any]], after: Sequence[Mapping[str, Any]]) -> list[str]:
    """Every value of a base row that differs after the extension, ``schema_version`` aside."""
    found = []
    for old, new in zip(before, after, strict=False):
        for name in im.COLUMN_NAMES:
            if name != "schema_version" and old.get(name) != new.get(name):
                found.append(f"{old['market']}/{old['segment']}/{old['symbol']}: {name} {old.get(name)!r} -> "
                             f"{new.get(name)!r}")
    if len(after) < len(before):
        found.append("base rows were removed")
    return found


# ── report ────────────────────────────────────────────────────────────────────
def _section(tickers: Sequence[Ticker], new_rows: Sequence[Mapping[str, Any]], base_us: Mapping[str, Any],
             members: set[str], current_members: set[str], profiles: Mapping[str, Any], delisted: Mapping[str, Any],
             collisions: list[str],
             lake_overlaps: list[str], as_of: date) -> dict[str, Any]:
    kinds: dict[str, int] = {}
    for row in new_rows:
        kind = json.loads(row["sources"])["holder"]
        kinds[kind] = kinds.get(kind, 0) + 1
    reuse = {"none": 0, "clean": 0, "ambiguous": 0}
    reasons: dict[str, int] = {}
    ambiguous, clean = [], []
    for t in tickers:
        reuse[t.reuse] += 1
        for reason in t.reasons:
            label = _DATE_RE.sub("<date>", reason)
            reasons[label] = reasons.get(label, 0) + 1
        if t.reuse == "ambiguous":
            ambiguous.append(f"{t.symbol}: {'; '.join(t.reasons)}")
        elif t.reuse == "clean":
            clean.append(f"{t.symbol}: " + ", ".join(
                f"{h.kind} {h.valid_from or '?'}..{h.valid_to or 'open'}" for h in t.holders))
    universe = [t.symbol for t in tickers]
    return {
        "as_of": as_of.isoformat(),
        "universe": {
            "tickers": len(universe),
            "sp500_members_past_and_present": len(members),
            "current_list_not_in_history": len(current_members - members),
            "base_us_rows": len(base_us),
            "with_fmp_profile": sum(1 for s in universe if s in profiles),
            "with_delisted_record": sum(1 for s in universe if s in delisted),
            "in_neither_profiles_nor_delisted": sum(1 for s in universe if s not in profiles and s not in delisted),
            "members_in_neither": sum(1 for s in members if s not in profiles and s not in delisted),
        },
        "rows_added": len(new_rows),
        "start_bounded_by_rename": sum(1 for r in new_rows if json.loads(r["sources"])["validity_from"]
                                       .startswith("fmp_symbol_changes")),
        "rows_added_by_holder": dict(sorted(kinds.items())),
        "rows_added_isin_basis": sum(1 for r in new_rows if r["id_basis"] == "ISIN"),
        "rows_added_symbol_basis": sum(1 for r in new_rows if r["id_basis"] == "SYMBOL"),
        "rows_added_day_precision": sum(1 for r in new_rows if r["validity_precision"] == DAY),
        "rows_added_no_dates": sum(1 for r in new_rows if r["validity_precision"] == NONE),
        "tickers_by_reuse": reuse,
        "ambiguity_reasons": dict(sorted(reasons.items())),
        "ambiguous_tickers": sorted(ambiguous),
        "clean_reuse_tickers": sorted(clean),
        "identity_in_doubt": sorted(t.symbol for t in tickers if t.identity_in_doubt),
        "isin_collisions": collisions,
        "delisted_inside_lake_years": sorted(lake_overlaps),
        "profile_exchange_not_accepted": sorted(
            f"{r['symbol']}: {(profiles.get(r['symbol']) or {}).get('exchange') or 'none given'}"
            for r in new_rows if json.loads(r["sources"])["holder"] in ("current", "merged", "inactive_profile")
            and r["venue"] == "US"),
    }


def _listed(items: Sequence[str]) -> list[str]:
    lines = [f"  - {item}" for item in items[:LIST_CAP]]
    if len(items) > LIST_CAP:
        lines.append(f"  - … {len(items) - LIST_CAP:,} more ({len(items):,} in all)")
    return lines


def render_markdown(report: Mapping[str, Any], *, build_id: str) -> str:
    section, base = report["us_extension"], report["base"]
    preview = report["preview"]
    u = section["universe"]
    lines = [
        "# Instrument master — US extension (story E12-S2)" + (" — PREVIEW" if preview else ""),
        "",
        f"{'Preview build' if preview else 'Build'} `{build_id}` · schema v{im.US_EXTENSION_SCHEMA_VERSION} · "
        f"extension v{EXTENSION_VERSION} · base build `{base['build_id']}` ({base['rows']:,} rows, copied unchanged "
        "apart from `schema_version`).",
        "",
    ]
    if preview:
        lines += ["> **PREVIEW.** At least one evidence table is a staged preview of UNAPPROVED quarantine data. "
                  "This build exists only outside the repository's data folder and is not for research.", ""]
    lines += ["## Evidence", ""]
    for key, rec in report["references"].items():
        state = "PREVIEW (unapproved)" if rec["preview"] else f"approved ({(rec['approval'] or {}).get('trust_state')})"
        lines.append(f"- {key}: `{rec['table']}` build `{rec['build_id']}`, {rec['rows']:,} rows, {state}")
    lines += [
        "",
        "## Universe",
        "",
        f"- Tickers covered: **{u['tickers']:,}** = S&P 500 raw tickers in the change log "
        f"({u['sp500_members_past_and_present']:,}), plus current constituents not in the log "
        f"({u['current_list_not_in_history']}), plus base US rows ({u['base_us_rows']})",
        f"- With an FMP profile: {u['with_fmp_profile']:,}; with a delisted record: {u['with_delisted_record']:,}; "
        f"in neither: **{u['in_neither_profiles_nor_delisted']:,}** ({u['members_in_neither']:,} of them S&P "
        "members). These get one undated SYMBOL row each; nothing is known about who held the ticker when.",
        "",
        "## Rows added",
        "",
        f"- **{section['rows_added']:,}** rows: {section['rows_added_isin_basis']:,} ISIN-based, "
        f"{section['rows_added_symbol_basis']:,} symbol-based; {section['rows_added_day_precision']:,} with dates "
        f"(DAY, enforced by the resolver), {section['rows_added_no_dates']:,} without any date.",
        "- By holder: " + ", ".join(f"{k} {v:,}" for k, v in section["rows_added_by_holder"].items()) + ".",
        f"- Start bounded by a dated rename into or out of the ticker: {section['start_bounded_by_rename']:,}.",
        "",
        "## Ticker reuse",
        "",
        "- Tickers by reuse: " + ", ".join(f"{k} {v:,}" for k, v in section["tickers_by_reuse"].items())
        + " (none = one holder row).",
        "- Ambiguity reasons (a ticker can have several): "
        + ("; ".join(f"{k}: {v:,}" for k, v in section["ambiguity_reasons"].items()) or "none") + ".",
        f"- Ambiguous tickers ({len(section['ambiguous_tickers']):,}):",
        *_listed(section["ambiguous_tickers"]),
        f"- Clean reuse — each holder separated by dates ({len(section['clean_reuse_tickers']):,}):",
        *_listed(section["clean_reuse_tickers"]),
        f"- Identity in doubt, so symbol-based even with an FMP ISIN ({len(section['identity_in_doubt']):,}): "
        + (", ".join(f"`{s}`" for s in section["identity_in_doubt"][:LIST_CAP]) or "none") + ".",
        f"- ISIN collisions ({len(section['isin_collisions'])}):",
        *_listed(section["isin_collisions"]),
        f"- Delisted records inside our own lake years, not added ({len(section['delisted_inside_lake_years'])}):",
        *_listed(section["delisted_inside_lake_years"]),
        f"- Base US rows with no FMP symbol, so nothing resolves to them; build on an enriched base "
        f"(E12-S1) to avoid this ({len(section['base_us_rows_without_fmp_symbol'])}): "
        + (", ".join(f"`{s}`" for s in section["base_us_rows_without_fmp_symbol"][:LIST_CAP]) or "none") + ".",
        f"- Base (lake) rows whose ticker changed hands by a dated rename inside our lake years "
        f"({len(section['base_rows_renamed_inside_lake_years'])}). The base row is kept unchanged; a membership "
        "spell of the earlier holder that ends inside the lake years still resolves to the lake row:",
        *_listed(section["base_rows_renamed_inside_lake_years"]),
        f"- Profiles on an exchange other than NASDAQ/NYSE/AMEX (venue `US`, symbol-based) "
        f"({len(section['profile_exchange_not_accepted'])}):",
        *_listed(section["profile_exchange_not_accepted"]),
        "",
        "## Limits",
        "",
        "- FMP's delisted list is 95.8% dated 2020 or later; most pre-2020 leavers have no dated record, so "
        "their tickers have either a current holder that may be another company, or no row with dates at all.",
        "- `listing_date` is FMP's IPO date claim; `sector`/`industry` are current classification only.",
        "- A rename is used only as a date (the last rename INTO a ticker bounds its current holder's start); "
        "rows are not linked across renames. The universe loader can follow renames (`us_universe.py`).",
        "",
    ]
    return "\n".join(lines)


# ── plan, build ───────────────────────────────────────────────────────────────
@dataclass(frozen=True)
class UsPlan:
    rows: list[dict[str, Any]]
    report: dict[str, Any]
    build_id: str
    base: dict[str, Any]
    preview: bool


def _base(data_root: Path, base_build_id: str) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    builds = [b for b in im.list_builds(data_root) if b["build_id"] == base_build_id]
    if not builds:
        raise InstrumentMasterError(f"no build {base_build_id!r} of {im.LAKE}/{im.TABLE}")
    meta = builds[0]
    if meta.get("schema_version") != im.SCHEMA_VERSION:
        raise InstrumentMasterError(f"base build {base_build_id} is schema {meta.get('schema_version')}; the US "
                                    f"extension builds on a schema {im.SCHEMA_VERSION} build only")
    return meta, im.read_instruments(Path(meta["build_dir"])).to_pylist()


def plan(data_root: Path, base_build_id: str, sources: ReferenceSources) -> UsPlan:
    """Read the base build and the evidence, work out the new table. Writes nothing."""
    data_root = Path(data_root)
    meta, base_rows = _base(data_root, base_build_id)
    refs = load_references(data_root, sources)
    rows, section = extend(base_rows, refs)
    identity = {"schema_version": im.US_EXTENSION_SCHEMA_VERSION, "extension_version": EXTENSION_VERSION,
                "base_build": base_build_id,
                "references": {k: r["build_id"] for k, r in refs.records.items()}}
    content = json.dumps(identity | {"rows": rows}, sort_keys=True, default=str)
    build_id = hashlib.sha256(content.encode()).hexdigest()[:16]
    report = {"base": {"build_id": base_build_id, "rows": len(base_rows),
                       "source_kind": (meta.get("source") or {}).get("kind")},
              "references": refs.records, "preview": refs.preview, "us_extension": section}
    return UsPlan(rows, report, build_id, meta, refs.preview)


def _real_data_root() -> Path:
    from backtesting.providers import fmp

    return fmp.DATA_ROOT.resolve()


def refuse_real_root(data_root: Path, what: str) -> None:
    resolved = Path(data_root).resolve()
    real = _real_data_root()
    if resolved == real or resolved.is_relative_to(real):
        raise InstrumentMasterError(f"{what} is refused for the repository's data folder ({real}); use a scratch "
                                    "data root")


def build(data_root: Path, base_build_id: str, sources: ReferenceSources, *,
          clock: Callable[[], datetime] = lambda: datetime.now(UTC)) -> dict[str, Any]:
    """Write the extended table into a NEW build directory beside the base build."""
    if sources.allow_unapproved:
        refuse_real_root(data_root, "a build that may use unapproved preview evidence")
    planned = plan(data_root, base_build_id, sources)
    root = im.table_root(data_root)
    already = existing_build(root / f"build={planned.build_id}")
    if already is not None:
        return already
    base_source = planned.base.get("source") or {}
    source = {"kind": "us_extension", "preview": planned.preview, "base_build": base_build_id,
              "lake_roots": base_source.get("lake_roots", []), "inputs": base_source.get("inputs", {}),
              "references": planned.report["references"], "extension_version": EXTENSION_VERSION}
    if base_source.get("enrichment"):
        source["enrichment"] = base_source["enrichment"]

    def write(tmp: Path) -> list[dict[str, Any]]:
        return write_parquet_files(im.COLUMNS_V2, {im.DATA_FILE: planned.rows}, tmp, metadata={
            "schema_version": str(im.US_EXTENSION_SCHEMA_VERSION), "table": im.TABLE,
            "builder_version": im.BUILDER_VERSION, "build_id": planned.build_id})

    def meta_for(files: list[dict[str, Any]]) -> dict[str, Any]:
        return {"build_id": planned.build_id, "kind": "reference_table", "lake": im.LAKE, "table": im.TABLE,
                "schema_version": im.US_EXTENSION_SCHEMA_VERSION, "builder_version": im.BUILDER_VERSION,
                "preview": planned.preview,
                "columns": [{"name": c.name, "type": c.type, "nullable": c.nullable} for c in im.COLUMNS_V2],
                "source": source, "coverage": planned.report, "rows": sum(f["rows"] for f in files), "files": files,
                "created_utc": clock().astimezone(UTC).isoformat(timespec="seconds")}

    return commit_build(root, planned.build_id, write, meta_for)


# ── preview staging (scratch data roots only) ─────────────────────────────────
def stage_preview_build(data_root: Path, curator: Curator, ingest_dir: Path, *, ingest_ref: str,
                        clock: Callable[[], datetime] = lambda: datetime.now(UTC)) -> dict[str, Any]:
    """Curate an UNAPPROVED quarantine ingest into a build of its table under a SCRATCH data root,
    marked ``preview`` and carrying no approval. Refused for the repository's data folder.

    This is how the US extension and the universe loader are previewed on real data before a
    person approves anything; ``promote`` remains the only path into the real lake."""
    from backtesting.providers import fmp
    from backtesting.providers.promote import _curate_rows, _write_tables, table_dir
    from backtesting.providers.validate import IngestView, load_report

    refuse_real_root(data_root, "staging a preview build")
    view = IngestView(fmp.load_fmp_catalog()[curator.dataset], Path(ingest_dir), ingest_ref=ingest_ref)
    if view.structural_errors():
        raise PromotionRefused("the ingest is damaged: " + "; ".join(f.message for f in view.structural_errors()))
    fingerprint = view.fingerprint()
    build_id = build_id_for(curator, provider=fmp.PROVIDER_ID, content_fingerprint=fingerprint)
    root = table_dir(data_root, curator)
    already = existing_build(root / f"build={build_id}")
    if already is not None:
        return already
    rows = _curate_rows(curator, view, provider=fmp.PROVIDER_ID)
    loaded = load_report(Path(ingest_dir))
    report, report_sha = loaded if loaded else ({}, None)

    def meta_for(files: list[dict[str, Any]]) -> dict[str, Any]:
        return {"build_id": build_id, "provider": fmp.PROVIDER_ID, "dataset": curator.dataset, "lake": curator.lake,
                "table": curator.table, "schema_version": curator.schema_version,
                "curator_version": curator.version, "preview": True,
                "columns": [{"name": c.name, "type": c.type, "nullable": c.nullable} for c in curator.all_columns()],
                "source": {"ingest": ingest_ref, "content_fingerprint": fingerprint, "responses": len(view.entries)},
                "gate": {"report_verdict_on_disk": report.get("verdict"), "report_sha256": report_sha},
                "approval": None, "rows": sum(f["rows"] for f in files), "files": files,
                "created_utc": clock().astimezone(UTC).isoformat(timespec="seconds")}

    return commit_build(root, build_id, lambda tmp: _write_tables(curator, rows, tmp, build_id=build_id), meta_for)


def resolver_rows(rows: Iterable[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    """The fields ``InstrumentResolver.from_rows`` reads, for callers holding full rows."""
    keep = ("instrument_id", "provider_symbols", "valid_from", "valid_to", "validity_precision",
            "sources", "listing_date")  # the last two: the resolver's renamed-in rule
    return [{k: r.get(k) for k in keep} for r in rows]
