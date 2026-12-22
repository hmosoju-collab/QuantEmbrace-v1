"""Instrument master built from our own evidence (story E08-S1, ADR-049).

One row per listed symbol the lake holds bars for, built BEFORE any provider data so
that identity rests on what we already have: FMP later enriches this table, it does
not define it.

Optional enrichment (story E12-S1): ``plan`` and ``build`` take an ``enrichment``
source of FMP profiles. The rows are first built exactly as below, then
``instrument_enrichment.enrich`` adds what its matching rules allow (a missing ISIN,
sector, industry, the BSE cross-listing, the US exchange). No value from the NSE equity
master is ever replaced; the build stops if one would be. ``build`` accepts only a
promoted profiles build; an unapproved quarantine ingest can be previewed with ``plan``
and nothing else. Without ``enrichment`` this module behaves as it did before that story.

Inputs (read-only):

    * lake directory NAMES under ``<root>/ohlcv/market=/segment=/symbol=/interval=/year=``
      for every lake root given (by default ``lake`` and ``lake_v2/nse-cal-v1``).
      No Parquet file is opened, so this works while the lake is evicted from local disk.
    * the NSE equity master ``reference/symbol_map/equity_l.csv`` (symbol, name, listing
      date, ISIN) — current listings only; it has no history
    * ``reference/us_universe.json`` — asset type for the US symbols it lists

What the evidence can and cannot give, stated in the table itself:

    * validity is known to the YEAR only (``validity_precision = "YEAR"``):
      ``valid_from`` is 1 January of the first year with a directory, ``valid_to`` is
      31 December of the last one, or empty when the symbol is present in the latest
      year of its market. Exact first and last bar dates need the Parquet contents.
    * a symbol absent from the equity master has no ISIN. It gets a row, an empty
      ``isin`` and a symbol-based ``instrument_id``; the report counts these.
    * the legacy lake wrote "&" and "/" as "_" in directory names
      (``download_bhavcopy.py``). Such a name is mapped back to the NSE symbol only when
      exactly one candidate is confirmed by the equity master or by another lake root;
      otherwise the directory name is kept and the row is flagged.

Output: ``lake/reference/instruments/build=<id>/part-0.parquet`` plus ``_build.json``,
written with the same new-directory-only rule as provider builds. No existing lake file
is opened for writing, modified or removed.

US extension (story E12-S2): ``instrument_us.py`` builds a NEW build on top of one of these,
adding a row for every S&P 500 ticker past and present from FMP reference evidence, at schema
version 2 (``COLUMNS_V2``: same columns, four of them nullable). ``read_instruments`` reads both
versions; builds made here are still version 1, so their ids do not change.

Standard library only, except that writing and reading Parquet import pyarrow lazily.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
import csv
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
import hashlib
import itertools
import json
from pathlib import Path
import re
from typing import Any

from backtesting.eviction import require_local
from backtesting.providers.base import ProviderError
from backtesting.providers.promote import (
    BUILD_META,
    Column,
    check_row,
    commit_build,
    existing_build,
    verify_build,
    write_parquet_files,
)

SCHEMA_VERSION = 1
BUILDER_VERSION = "1"
LAKE = "lake"  # the lake root the table is written under
TABLE = "reference/instruments"
DATA_FILE = "part-0.parquet"
DEFAULT_ROOTS = ("lake", "lake_v2/nse-cal-v1")
NSE_MASTER_REL = "reference/symbol_map/equity_l.csv"
US_UNIVERSE_REL = "reference/us_universe.json"

COLUMNS: tuple[Column, ...] = (
    Column("instrument_id", "string", nullable=False),
    Column("id_basis", "string", nullable=False),  # ISIN | SYMBOL
    Column("isin", "string"),
    Column("venue", "string", nullable=False),  # NSE; "US" until the exchange is known
    Column("market", "string", nullable=False),  # the lake's market= partition
    Column("segment", "string", nullable=False),  # the lake's segment= partition
    Column("symbol", "string", nullable=False),  # the venue's own symbol
    Column("symbol_resolution", "string", nullable=False),  # EXACT | LEGACY_DIR_CONFIRMED | LEGACY_DIR_UNRESOLVED
    Column("valid_from", "date", nullable=False),
    Column("valid_to", "date"),  # empty = open-ended
    Column("validity_precision", "string", nullable=False),  # YEAR
    Column("first_lake_year", "int64", nullable=False),
    Column("last_lake_year", "int64", nullable=False),
    Column("has_year_gap", "bool", nullable=False),
    Column("name", "string"),
    Column("asset_type", "string"),  # EQUITY | ETF | INDEX
    Column("currency", "string"),
    Column("country", "string"),
    Column("sector", "string"),
    Column("industry", "string"),
    Column("classification_asof", "date"),
    Column("listing_date", "date"),
    Column("delisting_date", "date"),
    Column("provider_symbols", "string", nullable=False),  # JSON object
    Column("sources", "string", nullable=False),  # JSON object: which evidence supplied what
    Column("lake_dirs", "string", nullable=False),  # JSON object: root -> {dir, years, intervals}
    Column("schema_version", "int64", nullable=False),
)
COLUMN_NAMES = tuple(c.name for c in COLUMNS)

# Schema version 2 (story E12-S2, US extension, ``instrument_us.py``): the same columns in the
# same order; four become nullable, because a US row added from FMP reference evidence may have
# no bars in our lake and no known start. Own-evidence builds (with or without the E12-S1
# enrichment) are still written at version 1, so their build ids do not change.
#   valid_from         null = start unknown (unbounded for the resolver)
#   first_lake_year, last_lake_year, has_year_gap   null = no bars for this row in our lake
# ``validity_precision`` gains DAY (dates from identity evidence, enforced by the resolver) and
# NONE (no dated evidence at all).
US_EXTENSION_SCHEMA_VERSION = 2
_V2_NULLABLE = frozenset({"valid_from", "first_lake_year", "last_lake_year", "has_year_gap"})
COLUMNS_V2: tuple[Column, ...] = tuple(Column(c.name, c.type, c.nullable or c.name in _V2_NULLABLE) for c in COLUMNS)


def readable_schema_versions() -> tuple[int, ...]:
    return tuple(sorted({SCHEMA_VERSION, US_EXTENSION_SCHEMA_VERSION}))

_ISIN_RE = re.compile(r"^[A-Z]{2}[A-Z0-9]{9}[0-9]$")
_YEAR_RE = re.compile(r"^year=(\d{4})$")
_MONTHS = {m: i for i, m in enumerate(
    ("JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"), start=1)}
_MASTER_COLUMNS = ("SYMBOL", "NAME OF COMPANY", "SERIES", "DATE OF LISTING", "ISIN NUMBER")
_MARKET_CURRENCY = {"NSE": "INR", "US": "USD"}
_US_TYPES = {"etf": "ETF", "stock": "EQUITY", "stocks": "EQUITY"}
_SAMPLE = 25


class InstrumentMasterError(ProviderError):
    """The inputs are inconsistent (a duplicate key, an unreadable file). Nothing was written."""


# ── inputs ────────────────────────────────────────────────────────────────────
@dataclass(frozen=True)
class SymbolDir:
    """One ``symbol=`` directory, described by names only."""

    root: str  # lake root, relative to the data root
    market: str
    segment: str
    dir_name: str  # the part after "symbol="
    years: tuple[int, ...]
    intervals: tuple[str, ...]


@dataclass(frozen=True)
class MasterRow:
    symbol: str
    name: str
    series: str
    listing_date: date | None
    isin: str | None


@dataclass
class Inputs:
    dirs: list[SymbolDir]
    master: dict[str, MasterRow]
    us_types: dict[str, str]
    oddities: list[str] = field(default_factory=list)
    invalid_isins: list[str] = field(default_factory=list)
    files: dict[str, dict[str, Any]] = field(default_factory=dict)  # input file -> sha256, rows


def isin_is_valid(value: str) -> bool:
    """Format and check digit (Luhn over the digits, letters expanded A=10 … Z=35)."""
    if not _ISIN_RE.match(value):
        return False
    digits = "".join(str(int(ch, 36)) for ch in value)
    total = 0
    for position, ch in enumerate(reversed(digits)):
        number = int(ch)
        if position % 2 == 1:
            number *= 2
            if number > 9:
                number -= 9
        total += number
    return total % 10 == 0


def _parse_listing_date(text: str) -> date | None:
    parts = text.strip().upper().split("-")
    try:
        return date(int(parts[2]), _MONTHS[parts[1]], int(parts[0]))
    except (IndexError, KeyError, ValueError):
        return None


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_nse_master(path: Path, inputs: Inputs) -> dict[str, MasterRow]:
    """The NSE equity master, keyed by symbol. A duplicate symbol or ISIN is an error."""
    path = Path(path)
    if not path.is_file():
        raise InstrumentMasterError(f"no NSE equity master at {path}")
    with open(path, encoding="utf-8-sig", newline="") as fh:
        reader = csv.reader(fh)
        header = [c.strip() for c in next(reader, [])]
        missing = [c for c in _MASTER_COLUMNS if c not in header]
        if missing:
            raise InstrumentMasterError(f"{path}: columns {missing} are missing from the header")
        index = {c: header.index(c) for c in _MASTER_COLUMNS}
        rows: dict[str, MasterRow] = {}
        by_isin: dict[str, str] = {}
        for raw in reader:
            if not any(cell.strip() for cell in raw):
                continue
            cell = {c: (raw[i].strip() if i < len(raw) else "") for c, i in index.items()}
            symbol = cell["SYMBOL"]
            if not symbol:
                raise InstrumentMasterError(f"{path}: a row has no SYMBOL")
            if symbol in rows:
                raise InstrumentMasterError(f"{path}: duplicate symbol {symbol!r}")
            isin: str | None = cell["ISIN NUMBER"].upper() or None
            if isin is not None and not isin_is_valid(isin):
                inputs.invalid_isins.append(f"{symbol}: {isin}")
                isin = None
            if isin is not None:
                if isin in by_isin:
                    raise InstrumentMasterError(
                        f"{path}: ISIN {isin} is given for both {by_isin[isin]!r} and {symbol!r}")
                by_isin[isin] = symbol
            rows[symbol] = MasterRow(symbol, cell["NAME OF COMPANY"], cell["SERIES"],
                                     _parse_listing_date(cell["DATE OF LISTING"]), isin)
    inputs.files[NSE_MASTER_REL] = {"sha256": _sha256_file(path), "rows": len(rows)}
    return rows


def load_us_types(path: Path, inputs: Inputs) -> dict[str, str]:
    """Asset type per US symbol from the universe file. A missing file means no types."""
    path = Path(path)
    if not path.is_file():
        inputs.oddities.append(f"{US_UNIVERSE_REL} is missing; US asset types are left empty")
        return {}
    try:
        symbols = json.loads(path.read_text(encoding="utf-8")).get("symbols", {})
    except (ValueError, AttributeError) as exc:
        raise InstrumentMasterError(f"{path}: not readable as the US universe file ({exc})") from exc
    types = {}
    for symbol, info in symbols.items():
        kind = _US_TYPES.get(str((info or {}).get("type", "")).lower())
        if kind:
            types[symbol] = kind
    inputs.files[US_UNIVERSE_REL] = {"sha256": _sha256_file(path), "symbols": len(symbols)}
    return types


def _subdirs(path: Path, prefix: str, where: str, oddities: list[str]) -> list[tuple[str, Path]]:
    out = []
    for entry in sorted(path.iterdir(), key=lambda p: p.name):
        if entry.name.startswith("."):
            continue  # .DS_Store and the like
        if entry.is_dir() and entry.name.startswith(prefix) and len(entry.name) > len(prefix):
            out.append((entry.name[len(prefix):], entry))
        else:
            oddities.append(f"{where}/{entry.name}: not a {prefix}… directory, ignored")
    return out


def scan_lake_root(data_root: Path, root: str, oddities: list[str]) -> list[SymbolDir]:
    """Every ``symbol=`` directory under one lake root. Reads directory names only."""
    base = Path(data_root) / root / "ohlcv"
    if not base.is_dir():
        raise InstrumentMasterError(f"lake root {root!r} has no ohlcv directory at {base}")
    found = []
    for market, market_dir in _subdirs(base, "market=", f"{root}/ohlcv", oddities):
        for segment, segment_dir in _subdirs(market_dir, "segment=", f"{root}/ohlcv/market={market}", oddities):
            where = f"{root}/ohlcv/market={market}/segment={segment}"
            for name, symbol_dir in _subdirs(segment_dir, "symbol=", where, oddities):
                years: set[int] = set()
                intervals = []
                for interval, interval_dir in _subdirs(symbol_dir, "interval=", f"{where}/symbol={name}", oddities):
                    intervals.append(interval)
                    for entry in interval_dir.iterdir():
                        match = _YEAR_RE.match(entry.name)
                        if match and entry.is_dir():
                            years.add(int(match.group(1)))
                        elif not entry.name.startswith("."):
                            oddities.append(f"{where}/symbol={name}/interval={interval}/{entry.name}: "
                                            "not a year=YYYY directory, ignored")
                if not years:
                    raise InstrumentMasterError(
                        f"{where}/symbol={name} has no year= directory; its validity cannot be derived")
                found.append(SymbolDir(root, market, segment, name, tuple(sorted(years)), tuple(sorted(intervals))))
    return found


def read_inputs(data_root: Path, roots: Sequence[str] = DEFAULT_ROOTS) -> Inputs:
    data_root = Path(data_root)
    inputs = Inputs(dirs=[], master={}, us_types={})
    require_local([data_root / NSE_MASTER_REL, data_root / US_UNIVERSE_REL], root=data_root, download_flag="--hydrate")
    inputs.master = load_nse_master(data_root / NSE_MASTER_REL, inputs)
    inputs.us_types = load_us_types(data_root / US_UNIVERSE_REL, inputs)
    for root in roots:
        inputs.dirs.extend(scan_lake_root(data_root, root, inputs.oddities))
    return inputs


# ── identity ──────────────────────────────────────────────────────────────────
def resolve_symbol(dir_name: str, known: set[str]) -> tuple[str, str]:
    """Map a directory name back to the venue symbol.

    The legacy downloader replaced "&" and "/" with "_". A name with "_" is resolved only
    when exactly one substitution is a known symbol; otherwise it is kept as it is.
    """
    if "_" not in dir_name:
        return dir_name, "EXACT"
    parts = dir_name.split("_")
    candidates = {
        "".join(itertools.chain.from_iterable(zip(parts, (*seps, ""), strict=True)))
        for seps in itertools.product("&/", repeat=len(parts) - 1)
    } & known
    if len(candidates) == 1:
        return candidates.pop(), "LEGACY_DIR_CONFIRMED"
    return dir_name, "LEGACY_DIR_UNRESOLVED"


def _row(market: str, segment: str, symbol: str, resolution: str, dirs: Sequence[SymbolDir],
         inputs: Inputs, latest_year: int) -> dict[str, Any]:
    years = sorted({y for d in dirs for y in d.years})
    first, last = years[0], years[-1]
    master = inputs.master.get(symbol) if (market, segment) == ("NSE", "EQ") else None
    isin = master.isin if master else None
    sources: dict[str, str] = {"validity": "lake_directory_names"}
    if master:
        sources["identity"] = "nse_equity_master"
        asset_type: str | None = "EQUITY"
    else:
        sources["identity"] = "lake_directory_names"
        asset_type = "INDEX" if segment == "INDICES" else inputs.us_types.get(symbol) if market == "US" else None
        if market == "US" and asset_type:
            sources["asset_type"] = "us_universe_file"
    currency = None if segment == "INDICES" else _MARKET_CURRENCY.get(market)
    if currency:
        sources["currency"] = "market_default"
    venue = market  # NSE is its own venue; a US exchange is not known from our own evidence
    return {
        "instrument_id": f"{isin}@{venue}" if isin else f"{venue}:{symbol}@{first}",
        "id_basis": "ISIN" if isin else "SYMBOL",
        "isin": isin,
        "venue": venue,
        "market": market,
        "segment": segment,
        "symbol": symbol,
        "symbol_resolution": resolution,
        "valid_from": date(first, 1, 1),
        "valid_to": None if last >= latest_year else date(last, 12, 31),
        "validity_precision": "YEAR",
        "first_lake_year": first,
        "last_lake_year": last,
        "has_year_gap": len(years) != last - first + 1,
        "name": (master.name or None) if master else None,
        "asset_type": asset_type,
        "currency": currency,
        "country": isin[:2] if isin else None,
        "sector": None,
        "industry": None,
        "classification_asof": None,
        "listing_date": master.listing_date if master else None,
        "delisting_date": None,
        "provider_symbols": json.dumps({"nse": symbol} if market == "NSE" and segment == "EQ" else {}, sort_keys=True),
        "sources": json.dumps(sources, sort_keys=True),
        "lake_dirs": json.dumps({d.root: {"dir": d.dir_name, "years": list(d.years), "intervals": list(d.intervals)}
                                 for d in dirs}, sort_keys=True),
        "schema_version": SCHEMA_VERSION,
    }


def build_rows(inputs: Inputs) -> tuple[list[dict[str, Any]], dict[tuple[str, str, str, str], str]]:
    """One row per (market, segment, symbol). Also returns, for every directory, the
    ``instrument_id`` of its row — the proof that each directory is covered."""
    # A name without "_" is taken as written; together with the master these confirm legacy names.
    known = set(inputs.master) | {d.dir_name for d in inputs.dirs if d.market == "NSE" and "_" not in d.dir_name}
    groups: dict[tuple[str, str, str], list[SymbolDir]] = {}
    how_resolved: dict[tuple[str, str, str], set[str]] = {}
    for d in inputs.dirs:
        symbol, how = resolve_symbol(d.dir_name, known) if d.market == "NSE" else (d.dir_name, "EXACT")
        key = (d.market, d.segment, symbol)
        clash = next((o for o in groups.get(key, []) if o.root == d.root), None)
        if clash is not None:
            raise InstrumentMasterError(
                f"duplicate key: {d.root} holds both symbol={clash.dir_name} and symbol={d.dir_name}, "
                f"which are the same {d.market} symbol {symbol!r}")
        groups.setdefault(key, []).append(d)
        how_resolved.setdefault(key, set()).add(how)
    latest = {market: max(y for d in inputs.dirs if d.market == market for y in d.years)
              for market in {d.market for d in inputs.dirs}}
    rows, covered, seen_ids = [], {}, {}
    for key in sorted(groups):
        market, segment, symbol = key
        resolution = next(h for h in ("LEGACY_DIR_UNRESOLVED", "LEGACY_DIR_CONFIRMED", "EXACT") if h in how_resolved[key])
        row = _row(market, segment, symbol, resolution, groups[key], inputs, latest[market])
        check_row({c.name: c for c in COLUMNS}, row, f"{market}/{segment}/{symbol}")
        if row["instrument_id"] in seen_ids:
            raise InstrumentMasterError(
                f"duplicate key: instrument_id {row['instrument_id']} for both {seen_ids[row['instrument_id']]} "
                f"and {market}/{segment}/{symbol}")
        seen_ids[row["instrument_id"]] = f"{market}/{segment}/{symbol}"
        rows.append(row)
        for d in groups[key]:
            covered[(d.root, d.market, d.segment, d.dir_name)] = row["instrument_id"]
    return rows, covered


# ── coverage report ───────────────────────────────────────────────────────────
def coverage(inputs: Inputs, rows: Sequence[Mapping[str, Any]],
             covered: Mapping[tuple[str, str, str, str], str]) -> dict[str, Any]:
    by_id = {r["instrument_id"]: r for r in rows}
    per_root: dict[str, dict[str, int]] = {}
    uncovered = []
    for d in inputs.dirs:
        slot = per_root.setdefault(f"{d.root} | market={d.market} | segment={d.segment}",
                                   {"symbol_dirs": 0, "with_row": 0, "with_isin": 0, "without_isin": 0})
        slot["symbol_dirs"] += 1
        row = by_id.get(covered.get((d.root, d.market, d.segment, d.dir_name), ""))
        if row is None:
            uncovered.append(f"{d.root}/market={d.market}/segment={d.segment}/symbol={d.dir_name}")
            continue
        slot["with_row"] += 1
        slot["with_isin" if row["isin"] else "without_isin"] += 1
    per_table: dict[str, dict[str, int]] = {}
    for row in rows:
        slot = per_table.setdefault(f"market={row['market']} | segment={row['segment']}",
                                    {"rows": 0, "with_isin": 0, "without_isin": 0, "open_ended": 0, "year_gap": 0})
        slot["rows"] += 1
        slot["with_isin" if row["isin"] else "without_isin"] += 1
        slot["open_ended"] += row["valid_to"] is None
        slot["year_gap"] += row["has_year_gap"]
    nse_eq = [r for r in rows if (r["market"], r["segment"]) == ("NSE", "EQ")]
    no_isin = [r for r in nse_eq if not r["isin"]]
    still = sorted(r["symbol"] for r in no_isin if r["valid_to"] is None)
    ended: dict[str, int] = {}
    for r in no_isin:
        if r["valid_to"] is not None:
            ended[str(r["last_lake_year"])] = ended.get(str(r["last_lake_year"]), 0) + 1
    in_lake = {r["symbol"] for r in nse_eq}
    confirmed, unresolved = [], []
    for r in rows:
        if r["symbol_resolution"] == "LEGACY_DIR_CONFIRMED":
            names = sorted({v["dir"] for v in json.loads(r["lake_dirs"]).values() if v["dir"] != r["symbol"]})
            confirmed.append(f"{', '.join(names)} -> {r['symbol']}")
        elif r["symbol_resolution"] == "LEGACY_DIR_UNRESOLVED":
            unresolved.append(r["symbol"])
    us = [r for r in rows if r["market"] == "US"]
    return {
        "inputs": inputs.files,
        "symbol_dirs_total": len(inputs.dirs),
        "symbol_dirs_with_row": len(inputs.dirs) - len(uncovered),
        "symbol_dirs_without_row": uncovered,
        "rows_total": len(rows),
        "rows_with_isin": sum(1 for r in rows if r["isin"]),
        "rows_without_isin": sum(1 for r in rows if not r["isin"]),
        "per_lake_root": dict(sorted(per_root.items())),
        "per_table_slice": dict(sorted(per_table.items())),
        "nse_eq_without_isin": {
            "count": len(no_isin),
            "still_in_latest_year": len(still),
            "still_in_latest_year_sample": still[:_SAMPLE],
            "ended_by_last_year": dict(sorted(ended.items())),
        },
        "master_symbols_not_in_any_lake": sorted(set(inputs.master) - in_lake),
        "invalid_isins_in_master": sorted(inputs.invalid_isins),
        "legacy_dir_names_confirmed": sorted(confirmed),
        "legacy_dir_names_unresolved": sorted(unresolved),
        "rows_with_year_gap": sum(1 for r in rows if r["has_year_gap"]),
        "us_rows_with_asset_type": sum(1 for r in us if r["asset_type"]),
        "us_rows_without_asset_type": sum(1 for r in us if not r["asset_type"]),
        "oddities": sorted(inputs.oddities),
    }


def render_markdown(report: Mapping[str, Any], *, build_id: str) -> str:
    def pct(part: int, whole: int) -> str:
        return f"{100 * part / whole:.1f}%" if whole else "—"

    enrichment = report.get("enrichment")
    if enrichment is None:
        head = ["# Instrument master — coverage report (story E08-S1)",
                "",
                f"Build id `{build_id}` · schema v{SCHEMA_VERSION} · builder v{BUILDER_VERSION}. "
                "Built from our own evidence only; no provider data."]
    else:
        from backtesting import instrument_enrichment as enr

        preview = bool(enrichment["source"].get("preview"))
        head = ["# Instrument master — coverage report with FMP enrichment (stories E08-S1, E12-S1)"
                + (" — PREVIEW" if preview else ""),
                "",
                (f"Preview id `{build_id}` (no build exists under it)" if preview else f"Build id `{build_id}`")
                + f" · schema v{SCHEMA_VERSION} · builder v{BUILDER_VERSION}. Built from our own evidence, then "
                f"enriched from FMP profiles: {enr.describe_source(enrichment['source'])}. "
                "Every count below is AFTER enrichment unless it says otherwise.",
                "",
                *enr.render_section(enrichment)[:-1]]
    lines = [
        *head,
        "",
        "## Acceptance",
        "",
        f"- `symbol=` directories scanned: **{report['symbol_dirs_total']:,}**; with a row: "
        f"**{report['symbol_dirs_with_row']:,}**; without: **{len(report['symbol_dirs_without_row'])}**.",
        f"- Rows: **{report['rows_total']:,}** — {report['rows_with_isin']:,} with an ISIN "
        f"({pct(report['rows_with_isin'], report['rows_total'])}), {report['rows_without_isin']:,} without.",
        "",
        "## Directories per lake root",
        "",
        "| Lake root and partition | `symbol=` directories | With a row | Row has ISIN | Row has no ISIN |",
        "|---|---|---|---|---|",
    ]
    for name, slot in report["per_lake_root"].items():
        lines.append(f"| {name} | {slot['symbol_dirs']:,} | {slot['with_row']:,} | {slot['with_isin']:,} | "
                     f"{slot['without_isin']:,} |")
    lines += ["", "## Rows in the table", "",
              "| Slice | Rows | With ISIN | Without ISIN | Open-ended validity | Gap in years |",
              "|---|---|---|---|---|---|"]
    for name, slot in report["per_table_slice"].items():
        lines.append(f"| {name} | {slot['rows']:,} | {slot['with_isin']:,} ({pct(slot['with_isin'], slot['rows'])}) | "
                     f"{slot['without_isin']:,} | {slot['open_ended']:,} | {slot['year_gap']:,} |")
    gap = report["nse_eq_without_isin"]
    lines += [
        "",
        "## NSE equity symbols without an ISIN",
        "",
        f"{gap['count']:,} lake symbols are absent from the current NSE equity master, so they have no ISIN here."
        if enrichment is None else
        f"{gap['count']:,} lake symbols are absent from the current NSE equity master and received no ISIN from "
        "FMP either (the reasons are counted in the enrichment section).",
        "",
        f"- Last seen before the lake's latest year (delisted, renamed or merged): "
        f"{gap['count'] - gap['still_in_latest_year']:,}. By last year: "
        + (", ".join(f"{y}: {n}" for y, n in gap["ended_by_last_year"].items()) or "none") + ".",
        f"- Still present in the latest year: {gap['still_in_latest_year']:,}. These are listed on NSE but not in "
        "the equity master file (other series or instrument types, or listings newer than the file). "
        f"First {min(_SAMPLE, gap['still_in_latest_year'])}: "
        + (", ".join(f"`{s}`" for s in gap["still_in_latest_year_sample"]) or "none") + ".",
        "",
        "## Other findings",
        "",
        f"- Legacy directory names mapped back to the NSE symbol ({len(report['legacy_dir_names_confirmed'])}): "
        + (", ".join(f"`{s}`" for s in report["legacy_dir_names_confirmed"]) or "none") + ".",
        f"- Legacy directory names left as they are, unconfirmed ({len(report['legacy_dir_names_unresolved'])}): "
        + (", ".join(f"`{s}`" for s in report["legacy_dir_names_unresolved"]) or "none") + ".",
        f"- Rows whose years are not contiguous: {report['rows_with_year_gap']:,} "
        "(a suspension, or a ticker reused by another company — directory names cannot tell which).",
        f"- Equity-master symbols with no lake directory ({len(report['master_symbols_not_in_any_lake'])}): "
        + (", ".join(f"`{s}`" for s in report["master_symbols_not_in_any_lake"]) or "none") + ".",
        f"- ISINs in the master that fail the format or check digit: {len(report['invalid_isins_in_master'])}.",
        f"- US rows with an asset type from the universe file: {report['us_rows_with_asset_type']}; without: "
        f"{report['us_rows_without_asset_type']}.",
        f"- Unexpected entries ignored during the scan: {len(report['oddities'])}"
        + ("." if not report["oddities"] else ": " + "; ".join(report["oddities"][:10]) + "."),
        "",
        "## Limits of this table",
        "",
        "- Validity is exact to the year, not the day (`validity_precision = YEAR`).",
        "- The equity master is one current file with no history: a renamed or delisted symbol cannot be "
        "matched to it, and a ticker's earlier owner cannot be told from its current one.",
        "- A row without an ISIN has a symbol-based `instrument_id` (`id_basis = SYMBOL`), which will change "
        "if an ISIN is added later.",
        *(["- US rows have venue `US`: the exchange is not known from our own files.",
           "- `sector`, `industry` and `delisting_date` are empty by design; no source for them exists yet."]
          if enrichment is None else
          ["- A US row keeps venue `US` unless FMP places its symbol on NASDAQ, NYSE or AMEX.",
           "- `sector` and `industry` are FMP's CURRENT classification, captured on `classification_asof`. "
           "They are not historical and must not be used as if they were known earlier.",
           "- An ISIN that came from FMP is marked in `sources` (`isin = fmp_profile`); the row's earlier "
           "symbol-based id is kept there as `previous_instrument_id`.",
           "- `delisting_date` is empty; no accepted source for it exists yet."]),
        "",
        "## Inputs",
        "",
    ]
    for name, info in report["inputs"].items():
        detail = ", ".join(f"{k} {v}" for k, v in info.items() if k != "sha256")
        lines.append(f"- `{name}` — {detail}, SHA-256 `{info['sha256']}`")
    return "\n".join(lines) + "\n"


# ── plan, build, read, snapshot ───────────────────────────────────────────────
@dataclass(frozen=True)
class Plan:
    rows: list[dict[str, Any]]
    report: dict[str, Any]
    build_id: str
    roots: tuple[str, ...]
    enrichment: dict[str, Any] | None = None  # where the FMP profiles came from; None = own evidence only
    preview: bool = False  # True when they came from unapproved quarantine data: never buildable


def _recheck(own_rows: Sequence[Mapping[str, Any]], rows: Sequence[Mapping[str, Any]],
             covered: Mapping[tuple[str, str, str, str], str]) -> dict[tuple[str, str, str, str], str]:
    """Prove the table's rules again on enriched rows: the same rows in the same order, every
    row fits the schema, every ``instrument_id`` is unique. Returns the directory -> id map."""
    key = lambda r: (r["market"], r["segment"], r["symbol"])  # noqa: E731
    if [key(r) for r in own_rows] != [key(r) for r in rows]:
        raise InstrumentMasterError("enrichment added, removed or reordered rows")
    columns = {c.name: c for c in COLUMNS}
    seen: dict[str, str] = {}
    for row in rows:
        where = "/".join(key(row))
        check_row(columns, row, where)
        if row["instrument_id"] in seen:
            raise InstrumentMasterError(f"duplicate key after enrichment: instrument_id {row['instrument_id']} "
                                        f"for both {seen[row['instrument_id']]} and {where}")
        seen[row["instrument_id"]] = where
    new_id = {old["instrument_id"]: new["instrument_id"] for old, new in zip(own_rows, rows, strict=True)}
    return {directory: new_id[old_id] for directory, old_id in covered.items()}


def plan(data_root: Path, roots: Sequence[str] = DEFAULT_ROOTS, *, enrichment: Any = None) -> Plan:
    """Read the inputs and work out the table and its report. Writes nothing.

    ``enrichment`` is an ``instrument_enrichment.PromotedProfiles`` or ``PreviewProfiles``.
    """
    inputs = read_inputs(data_root, roots)
    rows, covered = build_rows(inputs)
    identity: dict[str, Any] = {"schema_version": SCHEMA_VERSION, "builder_version": BUILDER_VERSION,
                                "roots": list(roots)}
    loaded = section = None
    if enrichment is not None:
        from backtesting import instrument_enrichment as enr

        loaded = enr.load_profiles(Path(data_root), enrichment)
        own_rows = rows
        rows, section = enr.enrich(own_rows, loaded.profiles)
        covered = _recheck(own_rows, rows, covered)
        identity["enrichment"] = loaded.identity
    report = coverage(inputs, rows, covered)
    if report["symbol_dirs_without_row"]:
        raise InstrumentMasterError(f"{len(report['symbol_dirs_without_row'])} symbol directories have no row")
    if loaded is not None and section is not None:
        report["enrichment"] = {"source": loaded.record, **section}
    content = json.dumps(identity | {"rows": rows}, sort_keys=True, default=str)
    return Plan(rows, report, hashlib.sha256(content.encode()).hexdigest()[:16], tuple(roots),
                enrichment=loaded.record if loaded else None, preview=bool(loaded and loaded.preview))


def table_root(data_root: Path) -> Path:
    return Path(data_root) / LAKE / TABLE


def build(data_root: Path, roots: Sequence[str] = DEFAULT_ROOTS, *, enrichment: Any = None,
          clock: Any = lambda: datetime.now(UTC)) -> dict[str, Any]:
    """Write the table into a NEW ``build=<id>`` directory. The same inputs give the same
    build id, so building again finds the build and writes nothing.

    ``enrichment`` may only be a promoted profiles build (``PromotedProfiles``). A preview
    of unapproved quarantine data is refused before anything is read."""
    if enrichment is not None:
        from backtesting import instrument_enrichment as enr

        enr.require_promoted(enrichment)
    planned = plan(data_root, roots, enrichment=enrichment)
    if planned.preview:
        raise InstrumentMasterError("a preview of unapproved quarantine data cannot be built into the lake")
    source: dict[str, Any] = {"kind": "own_evidence", "lake_roots": list(planned.roots),
                              "inputs": planned.report["inputs"]}
    if planned.enrichment is not None:
        source |= {"kind": "own_evidence_enriched_with_fmp_profiles", "enrichment": planned.enrichment}
    root = table_root(data_root)
    already = existing_build(root / f"build={planned.build_id}")
    if already is not None:
        return already

    def write(tmp: Path) -> list[dict[str, Any]]:
        return write_parquet_files(COLUMNS, {DATA_FILE: planned.rows}, tmp, metadata={
            "schema_version": str(SCHEMA_VERSION), "table": TABLE, "builder_version": BUILDER_VERSION,
            "build_id": planned.build_id})

    def meta_for(files: list[dict[str, Any]]) -> dict[str, Any]:
        return {
            "build_id": planned.build_id,
            "kind": "reference_table",
            "lake": LAKE,
            "table": TABLE,
            "schema_version": SCHEMA_VERSION,
            "builder_version": BUILDER_VERSION,
            "columns": [{"name": c.name, "type": c.type, "nullable": c.nullable} for c in COLUMNS],
            "source": source,
            "coverage": planned.report,
            "rows": sum(f["rows"] for f in files),
            "files": files,
            "created_utc": clock().astimezone(UTC).isoformat(timespec="seconds"),
        }

    return commit_build(root, planned.build_id, write, meta_for)


def list_builds(data_root: Path) -> list[dict[str, Any]]:
    root = table_root(data_root)
    builds = []
    require_local([p / BUILD_META for p in sorted(root.glob("build=*"))] if root.is_dir() else [],
                  root=root, download_flag="--hydrate")
    for path in sorted(root.glob("build=*")) if root.is_dir() else []:
        try:
            builds.append(json.loads((path / BUILD_META).read_text(encoding="utf-8")) | {"build_dir": str(path)})
        except (OSError, ValueError):
            continue
    return sorted(builds, key=lambda b: (b.get("created_utc", ""), b.get("build_id", "")))


def _choose(data_root: Path, build_id: str | None) -> dict[str, Any]:
    builds = list_builds(data_root)
    if not builds:
        raise InstrumentMasterError(f"no build of {LAKE}/{TABLE} exists; build it first")
    if build_id is None:
        if len(builds) > 1:
            raise InstrumentMasterError(f"{len(builds)} builds exist ({', '.join(b['build_id'] for b in builds)}); "
                                        "say which one with --build")
        return builds[0]
    match = [b for b in builds if b["build_id"] == build_id]
    if not match:
        raise InstrumentMasterError(f"no build {build_id!r} of {LAKE}/{TABLE}")
    return match[0]


def read_instruments(build_dir: Path) -> Any:
    """Load one build as a pyarrow Table. Fails on a modified build, a schema version this
    code does not know (it reads 1 and 2), or a column set other than the declared one."""
    build_dir = Path(build_dir)
    problems = verify_build(build_dir)
    if problems:
        raise InstrumentMasterError(f"{build_dir} does not match its own record: {'; '.join(problems[:3])}")
    import pyarrow.parquet as pq

    table = pq.read_table(build_dir / DATA_FILE, partitioning=None)
    version = (table.schema.metadata or {}).get(b"schema_version", b"").decode()
    readable = readable_schema_versions()
    if version not in {str(v) for v in readable}:
        raise InstrumentMasterError(f"{build_dir}: schema_version {version or 'missing'!r}, this code reads "
                                    f"{' and '.join(str(v) for v in readable)}")
    names = tuple(table.column_names)
    if names != COLUMN_NAMES:
        unknown, missing = sorted(set(names) - set(COLUMN_NAMES)), sorted(set(COLUMN_NAMES) - set(names))
        raise InstrumentMasterError(f"{build_dir}: columns differ from the declared schema "
                                    f"(unknown {unknown}, missing {missing})")
    return table


def snapshot(data_root: Path, build_id: str | None = None) -> dict[str, Any]:
    """Pin one build with ``qe.data.snapshot.create_snapshot``."""
    chosen = _choose(data_root, build_id)
    build_dir = Path(chosen["build_dir"])
    problems = verify_build(build_dir)
    if problems:
        raise InstrumentMasterError(f"build {chosen['build_id']} does not match its own record "
                                    f"({'; '.join(problems[:3])}); it will not be snapshotted")
    try:
        from qe.data.snapshot import create_snapshot
    except ImportError as exc:
        raise InstrumentMasterError(f"cannot import qe.data.snapshot ({exc}); run this from the repository "
                                    "with the research interpreter") from None
    files = [build_dir / f["path"] for f in chosen["files"]] + [build_dir / BUILD_META]
    scope = {"kind": "reference_table", "table": TABLE, "build_id": chosen["build_id"],
             "schema_version": chosen["schema_version"], "source": chosen["source"].get("kind", "own_evidence"),
             "lake_roots": chosen["source"]["lake_roots"]}
    enrichment = chosen["source"].get("enrichment")
    if enrichment:  # an enriched build says so in its snapshot, with the approval it rests on
        approval = enrichment.get("approval") or {}
        scope["enrichment"] = {"table": enrichment.get("table"), "build_id": enrichment.get("build_id"),
                               "trust_state": approval.get("trust_state"),
                               "backtest_eligible": approval.get("backtest_eligible")}
    return create_snapshot(Path(data_root) / LAKE, files, scope)

