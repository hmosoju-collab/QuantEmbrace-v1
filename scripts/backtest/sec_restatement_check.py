#!/usr/bin/env python3
"""E11-S1 follow-up: do FMP's US statements carry RESTATED values under the ORIGINAL filing date?

    python scripts/backtest/sec_restatement_check.py plan [options]          # no network, writes nothing
    python scripts/backtest/sec_restatement_check.py run --fetch [options]   # fetch SEC company facts, then report
    python scripts/backtest/sec_restatement_check.py run --resume [options]  # report from the cache, no network

Why. A US statement row in the lake is FILED: its ``available_at`` comes from FMP's ``filingDate``.
If FMP replaced the value with a later restatement but kept the original filing date, a backtest
sees the restated number before it was public (lookahead). Review finding #8 (AAPL FY2009 differs
on every line between FMP's standard and as-reported statements). The US statement builds are
promoted with ``backtest_eligible = false`` until this is measured.

Source of truth. SEC XBRL company facts (``data.sec.gov/api/xbrl/companyfacts/CIK##########.json``).
Every fact carries ``accn``, ``form``, ``fy``, ``fp``, ``filed`` and its own period (``start``/``end``,
or ``end`` alone for a balance-sheet instant). The value AS FIRST FILED for a period is the one in
the earliest filing that reports that period; restatements are later filings reporting it again
with a different value.

How a comparison works (one FMP row, one line item):
    * Periods are aligned by DATES, never by ``fy``/``fp``: those describe the filing, so the FY2011
      10-K's comparative FY2010 and FY2009 facts are all labelled fy=2011. A fact matches when its
      ``end`` is within ``END_TOLERANCE_DAYS`` of FMP's ``period_end`` (closest wins) and, for a flow
      item, its duration fits the frequency (annual 350-380 days, quarter 80-100: a 6- or 9-month
      year-to-date fact is never a quarter). Balance-sheet items match instants only.
    * Tags come from ``curators_fundamentals.AS_REPORTED_TAGS`` (plus capex), case-insensitive. All
      tags of an item are pooled, so a filer that moved from SalesRevenueNet to
      RevenueFromContractWithCustomer... keeps one history; within one filing the higher-priority
      tag wins. Values agree within ``AGREE_REL_TOL`` (0.5 %), the as-reported check's rule.
    * The earliest filing counts as the ORIGINAL only if it came within ``ORIGINAL_MAX_LAG_DAYS`` of
      the period end; otherwise SEC's first value is itself a later comparative (periods whose
      original filing predates XBRL) and the row is NO_SEC_ORIGINAL.

Classes:
    OK                  FMP equals SEC's first-filed value.
    LOOKAHEAD_RISK      FMP equals a value first filed AFTER the original, and after FMP's own
                        filing date: the lake makes it visible too early.
    RESTATED_BUT_DATED  FMP equals a later value, but FMP's filing date is on or after that filing.
    SPLIT_ADJUSTED      per-share item; original / FMP is a whole-number ratio (a later split).
    DEFINITION_OTHER    neither: a different definition, aggregation or tag choice.
    NO_SEC_FACT         no SEC fact for that item and period (tag not used, FMP-derived Q4, ...).
    NO_SEC_ORIGINAL     SEC's first value came too late to be the original.
    NO_FMP_VALUE        FMP has no value for the item.
Rates are over the comparable classes (the first five). The headline is FILED rows.

The pre-registered reading of the result is ``RULE`` below; the report states what it would mean
for ``backtest_eligible``. This script never edits governance/providers/fmp-datasets.toml:
eligibility is a person's decision.

Network and the User-Agent:
    * Nothing is requested unless ``run --fetch`` is given AND ``SEC_USER_AGENT`` is set (environment,
      else the repository's .env, read only at that moment). SEC asks for "<organisation or name>
      <contact email>"; a value without both is refused. The value is never printed, logged or
      written: the ingest records only that it was set.
    * Pacing: at most one request per ``MIN_INTERVAL_S`` (4/s; SEC allows 10/s). 403 or 429 stops the
      job. ``--max-requests`` is a hard cap (default: the companies to fetch, plus one).
    * Requests: one per sampled company, plus one for SEC's company_tickers.json only with
      ``--fetch-tickers``. Symbol -> CIK comes first from a local map (``--cik-map``, SEC's
      company_tickers.json format or "SYMBOL,CIK" lines), then from the FMP profiles build in the lake.
    * Cache: backtest-data/raw/sec_companyfacts/ingest=<UTC timestamp>/CIK##########.json.gz plus
      _manifest.jsonl and _ingest.json. Resumable: a company already cached (or answered 404) is not
      requested again; rerun with ``--resume`` (latest ingest) or ``--ingest <timestamp>``.

Lake reads: only the sampled symbols' files of the three US statement builds and the profiles
build, after an iCloud-eviction check (``--hydrate`` downloads exactly the evicted ones, per file).
Each statement file is checked against its build's _build.json (size and SHA-256) before use.

Output: docs/fmp/evidence/E11-S1-sec-restatement-results.{md,json} (``--out-dir`` to change).

Exit codes: 0 report written / plan printed; 2 fetch stopped or incomplete (rerun to resume);
1 refused or bad input. Backtest research only: no broker, no paper/live state, no AWS.
Needs pyarrow (research interpreter) to read the lake.
"""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
import gzip
import hashlib
import io
import json
import os
from pathlib import Path
import sys
import time
from typing import Any
import urllib.error
import urllib.request

_REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_REPO / "services"))

from backtesting import eviction  # noqa: E402
from backtesting.providers.base import ProviderError  # noqa: E402
from backtesting.providers.credentials import Redactor, load_secret  # noqa: E402
from backtesting.providers.fmp.curators_fundamentals import (  # noqa: E402
    AGREE_REL_TOL,
    AS_REPORTED_TAGS,
    CORE_FIELDS,
    PER_SHARE_ITEMS,
    _agree,
    _split_ratio,
)
from backtesting.reference_tables import fundamentals_file  # noqa: E402

# ── inputs ───────────────────────────────────────────────────────────────────
DATA = _REPO / "backtest-data"
FUND = DATA / "lake" / "fundamentals"
DEFAULT_BUILDS = {
    "income": FUND / "dataset=income_statement" / "build=38589d0e972f2ac4",
    "balance": FUND / "dataset=balance_sheet_statement" / "build=04c6bfa65b6e4e01",
    "cashflow": FUND / "dataset=cash_flow_statement" / "build=d71704886687e0ef",
}
EXPECTED_DATASET = {"income": "income_statement", "balance": "balance_sheet_statement",
                    "cashflow": "cash_flow_statement"}
PROFILES_ROOT = DATA / "lake" / "reference" / "fmp_profiles"
CACHE_ROOT = DATA / "raw" / "sec_companyfacts"
EVIDENCE = _REPO / "docs" / "fmp" / "evidence"
REPORT_STEM = "E11-S1-sec-restatement-results"
ENV_FILE = _REPO / ".env"
BUILD_META = "_build.json"

# ── SEC ──────────────────────────────────────────────────────────────────────
UA_ENV = "SEC_USER_AGENT"
FACTS_URL = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json"
TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"
TICKERS_FILE = "company_tickers.json.gz"
MIN_INTERVAL_S = 0.25  # <= 4 requests/s (operator rule <= 5/s; SEC's limit 10/s)
TIMEOUT_S = 60
STOP_STATUSES = (401, 403, 429)
# Size of one companyfacts JSON, uncompressed [ESTIMATE, not measured here]: small filers ~0.5 MB,
# typical large caps 2-5 MB, the largest (big banks, long-history conglomerates) up to ~15 MB.
EST_MB_LOW, EST_MB_TYPICAL, EST_MB_HIGH = 1.0, 3.0, 15.0
EST_GZIP_RATIO = 8.0  # JSON of numbers and dates compresses ~6-12x [ESTIMATE]
EST_TICKERS_MB = 0.8

# ── sampling ─────────────────────────────────────────────────────────────────
DEFAULT_SAMPLE = 60
ANCHORS = ("AAPL",)  # the review's example; always in the default sample
SEED = "e11-s1-sec-restatement"
HISTORY_BUCKETS = ((30, "FMP history >= 30 y"), (17, "FMP history 17-29 y"), (0, "FMP history <= 16 y"))
MIN_ANNUAL_ROWS = 3  # the stratified sample skips symbols with less history than this
SAMPLE_COUNTRY = "US"  # 10-K filers; 20-F/40-F filers report IFRS and mostly annually (anchors/--symbols exempt)

# ── comparison ───────────────────────────────────────────────────────────────
SEC_TAGS: dict[str, tuple[str, ...]] = {**AS_REPORTED_TAGS,
                                        "capex": ("paymentstoacquirepropertyplantandequipment",)}
ABS_ITEMS = frozenset({"capex"})  # FMP stores capex as a negative cash flow; SEC as a positive payment
ITEM_STATEMENT = {item: st for st, fields in CORE_FIELDS.items() for item in fields.values()}
STATEMENT_ITEMS = {st: tuple(i for i in fields.values() if i in SEC_TAGS) for st, fields in CORE_FIELDS.items()}
UNMAPPED_ITEMS = tuple(sorted(set(ITEM_STATEMENT) - set(SEC_TAGS)))
INSTANT_STATEMENTS = frozenset({"balance"})
FREQS = ("annual", "quarter")
DURATION_DAYS = {"annual": (350, 380), "quarter": (80, 100)}
END_TOLERANCE_DAYS = 7
ORIGINAL_MAX_LAG_DAYS = {"annual": 180, "quarter": 120}
XBRL_FROM = date(2008, 1, 1)  # rows ending earlier cannot have an XBRL original; counted, not compared
ERAS = ((2008, 2010), (2011, 2013), (2014, 2016), (2017, 2019), (2020, 2022), (2023, 9999))
READ_COLUMNS = ("symbol", "fiscal_year", "fiscal_period", "period_end", "reported_currency", "filing_date",
                "available_at", "available_at_quality", "extra")

OK, LOOKAHEAD, DATED, SPLIT, OTHER = "OK", "LOOKAHEAD_RISK", "RESTATED_BUT_DATED", "SPLIT_ADJUSTED", "DEFINITION_OTHER"
NO_SEC, NO_ORIG, NO_FMP = "NO_SEC_FACT", "NO_SEC_ORIGINAL", "NO_FMP_VALUE"
COMPARABLE = (OK, LOOKAHEAD, DATED, SPLIT, OTHER)
CLASSES = (*COMPARABLE, NO_SEC, NO_ORIG, NO_FMP)

# Pre-registered reading (set before any SEC data was fetched, 2026-12-22). Population: FILED rows,
# comparable classes. Rates are LOOKAHEAD_RISK / comparable.
RULE = {"population": "FILED rows; comparable classes", "pooled_max": 0.01, "item_max": 0.02,
        "min_comparable": 1000, "min_item_comparable": 100, "other_caveat": 0.25}
EXAMPLES = 60


class CheckError(ProviderError):
    """Refused: bad input, missing cache, missing User-Agent, a lake file that does not match its build."""


class FetchStopped(ProviderError):
    """The fetch stopped before it was complete; rerun to resume."""


# ── small helpers ────────────────────────────────────────────────────────────
def _d(value: Any) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if not isinstance(value, str):
        return None
    try:
        return date.fromisoformat(value.strip()[:10])
    except ValueError:
        return None


def _num(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    out = float(value)
    return out if out == out and abs(out) != float("inf") else None


def _cik(value: Any) -> int | None:
    text = str(value).strip() if value is not None else ""
    return int(text) if text.isdigit() and int(text) > 0 else None


def era_of(year: int) -> str:
    for lo, hi in ERAS:
        if lo <= year <= hi:
            return f"{lo}+" if hi == 9999 else f"{lo}-{hi}"
    return "pre-2008"


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _atomic_write(path: Path, data: bytes) -> None:
    tmp = path.with_name(f".{path.name}.tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)


# ── the User-Agent ───────────────────────────────────────────────────────────
def user_agent(env_file: Path | None) -> str:
    """SEC_USER_AGENT from the environment, else ``env_file``. Raises CheckError naming the variable,
    never its value."""
    try:
        value = load_secret(UA_ENV, env_file, min_length=6)
    except ProviderError as exc:
        raise CheckError(f"{exc} Set {UA_ENV} to '<organisation or name> <contact email>' as SEC requires, "
                         "then rerun with --fetch.") from None
    parts = value.split()
    if len(parts) < 2 or not any("@" in p and "." in p.split("@")[-1] for p in parts):
        raise CheckError(f"{UA_ENV} is set but does not look like '<organisation or name> <contact email>' "
                         "(SEC's required form); its value is not shown. Nothing was sent.")
    return value


# ── SEC client ───────────────────────────────────────────────────────────────
Opener = Callable[[str, Mapping[str, str]], tuple[int, bytes]]


def _urlopen(url: str, headers: Mapping[str, str]) -> tuple[int, bytes]:
    request = urllib.request.Request(url, headers=dict(headers))
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_S) as resp:
            status, body = resp.status, resp.read()
            encoding = (resp.headers.get("Content-Encoding") or "").lower()
    except urllib.error.HTTPError as exc:
        return exc.code, b""
    if "gzip" in encoding:
        body = gzip.decompress(body)
    return status, body


class SecClient:
    """Paced GETs with the operator's User-Agent. The value lives only in this object's headers."""

    def __init__(self, ua: str, *, opener: Opener | None = None, sleep: Callable[[float], Any] = time.sleep,
                 clock: Callable[[], float] = time.monotonic, min_interval: float = MIN_INTERVAL_S,
                 max_requests: int | None = None):
        if not ua:
            raise CheckError(f"{UA_ENV} is empty; nothing was sent")
        self._headers = {"User-Agent": ua, "Accept-Encoding": "gzip", "Accept": "application/json"}
        self._opener = opener or _urlopen
        self._sleep, self._clock, self._min = sleep, clock, min_interval
        self._last: float | None = None
        self.max_requests = max_requests
        self.requests = 0
        self.redact = Redactor(ua)

    def __repr__(self) -> str:
        return f"SecClient(<user agent>, requests={self.requests})"

    def get(self, url: str) -> tuple[int, bytes]:
        if self.max_requests is not None and self.requests >= self.max_requests:
            raise FetchStopped(f"request cap reached ({self.max_requests}); rerun with --resume to continue")
        if self._last is not None:
            wait = self._last + self._min - self._clock()
            if wait > 0:
                self._sleep(wait)
        self._last = self._clock()
        self.requests += 1
        try:
            return self._opener(url, self._headers)
        except (OSError, ValueError) as exc:  # URLError, timeouts, bad gzip
            raise FetchStopped(self.redact(f"{url}: {type(exc).__name__}: {exc}")) from None


# ── the lake ─────────────────────────────────────────────────────────────────
@dataclass(frozen=True)
class Build:
    statement: str
    path: Path
    build_id: str
    dataset: str
    approval: Mapping[str, Any]
    files: Mapping[str, Mapping[str, Any]]  # rel path -> {rows, size, sha256}


def open_build(statement: str, path: Path) -> Build:
    meta_path = Path(path) / BUILD_META
    eviction.require_local([meta_path], root=path, download_flag="--hydrate")
    if not meta_path.is_file():
        raise CheckError(f"{statement}: no {BUILD_META} in {path}")
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    dataset = str(meta.get("dataset", ""))
    if dataset != EXPECTED_DATASET[statement]:
        raise CheckError(f"{path} is a build of {dataset!r}, expected {EXPECTED_DATASET[statement]!r}")
    files = {f["path"]: f for f in meta.get("files", [])}
    return Build(statement, Path(path), str(meta.get("build_id") or path.name.removeprefix("build=")),
                 dataset, meta.get("approval") or {}, files)


def latest_build(root: Path) -> Path:
    builds = sorted(p for p in Path(root).glob("build=*") if (p / BUILD_META).exists())
    if not builds:
        raise CheckError(f"no build under {root}")

    def created(p: Path) -> str:
        eviction.require_local([p / BUILD_META], root=root, download_flag="--hydrate")
        return str(json.loads((p / BUILD_META).read_text(encoding="utf-8")).get("created_utc", ""))

    return max(builds, key=lambda p: (created(p), p.name))


def load_profiles(build_dir: Path) -> dict[str, dict[str, Any]]:
    """fmp_symbol -> {sector, cik, is_etf, is_fund, country} from the FMP profiles build."""
    import pyarrow.parquet as pq

    path = Path(build_dir) / "part-0.parquet"
    eviction.require_local([path], root=build_dir, download_flag="--hydrate")
    table = pq.read_table(path, columns=["fmp_symbol", "sector", "cik", "is_etf", "is_fund", "country"], partitioning=None)
    return {r["fmp_symbol"]: r for r in table.to_pylist() if r.get("fmp_symbol")}


def load_cik_map(path: Path) -> dict[str, int]:
    """SEC's company_tickers.json shape ({"0": {"cik_str": 320193, "ticker": "AAPL"}, ...}, plain or .gz),
    or text lines "SYMBOL,CIK". Symbols upper-cased."""
    raw = Path(path).read_bytes()
    if raw[:2] == b"\x1f\x8b":
        raw = gzip.decompress(raw)
    text = raw.decode("utf-8")
    out: dict[str, int] = {}
    if text.lstrip().startswith("{"):
        body = json.loads(text)
        for entry in body.values() if isinstance(body, dict) else []:
            if isinstance(entry, dict) and _cik(entry.get("cik_str")) and entry.get("ticker"):
                out.setdefault(str(entry["ticker"]).upper(), _cik(entry["cik_str"]))
        return out
    for line in text.splitlines():
        if not line.strip() or line.lstrip().startswith("#") or "," not in line:
            continue
        symbol, _, cik = line.partition(",")
        if _cik(cik):
            out.setdefault(symbol.strip().upper(), _cik(cik))
    return out


def file_rel(statement: str, freq: str, symbol: str) -> str:
    return fundamentals_file("US", statement, freq, symbol)


def read_rows(build: Build, rel: str) -> list[dict[str, Any]]:
    """One statement file, checked against its build's record (size and SHA-256) before it is read."""
    import pyarrow.parquet as pq

    entry = build.files.get(rel)
    if entry is None:
        return []
    data = (build.path / rel).read_bytes()
    if len(data) != entry.get("size") or _sha256(data) != entry.get("sha256"):
        raise CheckError(f"{build.dataset}/build={build.build_id}/{rel} does not match its {BUILD_META}")
    columns = [*READ_COLUMNS, *CORE_FIELDS[build.statement].values()]
    return pq.read_table(io.BytesIO(data), columns=columns).to_pylist()


# ── the sample ───────────────────────────────────────────────────────────────
@dataclass(frozen=True)
class Pick:
    symbol: str
    cik: int
    sector: str
    history: str
    annual_rows: int


def history_bucket(rows: int) -> str:
    return next(label for floor, label in HISTORY_BUCKETS if rows >= floor)


def choose_sample(income: Build, profiles: Mapping[str, Mapping[str, Any]], cik_map: Mapping[str, int], *,
                  n: int = DEFAULT_SAMPLE, seed: str = SEED, symbols: Sequence[str] | None = None,
                  anchors: Sequence[str] = ANCHORS) -> tuple[list[Pick], list[str]]:
    """(picks, problems). Stratified by (sector, history length) from the lake's income build: strata
    are visited round-robin, each in a seeded hash order, so the sample is spread and reproducible.
    Candidates are US-domiciled operating companies (not ETFs or funds) with a CIK and at least
    ``MIN_ANNUAL_ROWS`` annual rows; ``anchors`` and an explicit ``symbols`` list skip those filters."""
    prefix, suffix = "market=US/statement=income/freq=annual/symbol=", "/part-0.parquet"
    annual = {rel[len(prefix):-len(suffix)]: int(e.get("rows", 0)) for rel, e in income.files.items()
              if rel.startswith(prefix) and rel.endswith(suffix)}
    problems: list[str] = []

    def pick(symbol: str) -> Pick | None:
        prof = profiles.get(symbol) or {}
        cik = cik_map.get(symbol.upper()) or _cik(prof.get("cik"))
        if symbol not in annual:
            problems.append(f"{symbol}: no annual income file in build {income.build_id}")
            return None
        if cik is None:
            problems.append(f"{symbol}: no CIK (not in the local map or the FMP profile)")
            return None
        return Pick(symbol, cik, str(prof.get("sector") or "Unknown"), history_bucket(annual[symbol]), annual[symbol])

    if symbols:
        chosen = [p for p in (pick(s.strip()) for s in dict.fromkeys(symbols) if s.strip()) if p]
        return chosen, problems
    out = [p for p in (pick(a) for a in anchors) if p]
    taken = {p.symbol for p in out} | {p.cik for p in out}
    strata: dict[tuple[str, str], list[str]] = defaultdict(list)
    for symbol in annual:
        prof = profiles.get(symbol) or {}
        if prof.get("is_etf") or prof.get("is_fund") or annual[symbol] < MIN_ANNUAL_ROWS:
            continue
        if str(prof.get("country") or "").upper() != SAMPLE_COUNTRY:
            continue
        if not (cik_map.get(symbol.upper()) or _cik(prof.get("cik"))):
            continue
        strata[(str(prof.get("sector") or "Unknown"), history_bucket(annual[symbol]))].append(symbol)
    queues = {k: sorted(v, key=lambda s: _sha256(f"{seed}:{s}".encode())) for k, v in sorted(strata.items())}
    while len(out) < n and any(queues.values()):
        for key in list(queues):
            while queues[key] and len(out) < n:
                symbol = queues[key].pop(0)
                p = pick(symbol)
                if p and p.symbol not in taken and p.cik not in taken:  # share classes share a CIK
                    out.append(p)
                    taken |= {p.symbol, p.cik}
                    break
    return out, problems


# ── SEC company facts ────────────────────────────────────────────────────────
@dataclass(frozen=True)
class Obs:
    filed: date
    accn: str
    form: str
    value: float
    tag: str
    start: date | None
    end: date

    def as_dict(self) -> dict[str, Any]:
        return {"value": self.value, "filed": self.filed.isoformat(), "form": self.form, "accn": self.accn,
                "tag": self.tag, "start": self.start.isoformat() if self.start else None, "end": self.end.isoformat()}


class CompanyFacts:
    """The us-gaap facts of one company, indexed by lower-case tag -> unit -> facts."""

    def __init__(self, payload: Mapping[str, Any]):
        self.cik = _cik(payload.get("cik"))
        self.name = str(payload.get("entityName") or "")
        gaap = (payload.get("facts") or {}).get("us-gaap") or {}
        self.by_tag: dict[str, Mapping[str, list[Mapping[str, Any]]]] = {
            str(tag).lower(): (body or {}).get("units") or {} for tag, body in gaap.items()}

    def observations(self, item: str, *, unit: str, freq: str, period_end: date, instant: bool) -> list[Obs]:
        """One observation per filing that reports this item for this period, oldest first."""
        found: list[tuple[int, int, Obs]] = []  # (end distance, tag rank, obs)
        lo, hi = DURATION_DAYS[freq]
        for rank, tag in enumerate(SEC_TAGS[item]):
            for fact in self.by_tag.get(tag, {}).get(unit, ()):
                end, filed, value = _d(fact.get("end")), _d(fact.get("filed")), _num(fact.get("val"))
                if end is None or filed is None or value is None:
                    continue
                distance = abs((end - period_end).days)
                if distance > END_TOLERANCE_DAYS:
                    continue
                start = _d(fact.get("start"))
                if instant != (start is None):
                    continue
                if start is not None and not lo <= (end - start).days <= hi:
                    continue
                found.append((distance, rank, Obs(filed, str(fact.get("accn") or ""), str(fact.get("form") or ""),
                                                  value, tag, start, end)))
        if not found:
            return []
        closest = min(f[0] for f in found)
        per_filing: dict[str, Obs] = {}
        for _, _, obs in sorted((f for f in found if f[0] == closest), key=lambda f: (f[1], f[2].filed, f[2].accn)):
            per_filing.setdefault(obs.accn or f"{obs.filed}", obs)  # the best-ranked tag within one filing
        return sorted(per_filing.values(), key=lambda o: (o.filed, o.accn))


@dataclass(frozen=True)
class Result:
    cls: str
    original: Obs | None = None
    first_match: Obs | None = None
    latest: Obs | None = None
    restated: bool = False


def classify(item: str, fmp_value: float | None, obs: Sequence[Obs], *, freq: str, period_end: date,
             fmp_date: date | None) -> Result:
    """One FMP value against SEC's observations of the same item and period (oldest first)."""
    if fmp_value is None:
        return Result(NO_FMP)
    if not obs:
        return Result(NO_SEC)

    def norm(x: float) -> float:
        return abs(x) if item in ABS_ITEMS else x

    value = norm(float(fmp_value))
    original, latest = obs[0], obs[-1]
    restated = any(not _agree(norm(o.value), norm(original.value)) for o in obs[1:])
    if (original.filed - period_end).days > ORIGINAL_MAX_LAG_DAYS[freq]:
        return Result(NO_ORIG, original, None, latest, restated)
    if _agree(value, norm(original.value)):
        return Result(OK, original, original, latest, restated)
    if item in PER_SHARE_ITEMS and _split_ratio(value, norm(original.value)):
        return Result(SPLIT, original, None, latest, restated)
    first = next((o for o in obs[1:] if _agree(value, norm(o.value))), None)
    if first is None:
        return Result(OTHER, original, None, latest, restated)
    if fmp_date is not None and first.filed <= fmp_date:
        return Result(DATED, original, first, latest, restated)
    return Result(LOOKAHEAD, original, first, latest, restated)


def compare_rows(pick: Pick, statement: str, freq: str, rows: Iterable[Mapping[str, Any]],
                 facts: CompanyFacts) -> tuple[list[dict[str, Any]], int]:
    """(records, rows skipped because they end before XBRL)."""
    records: list[dict[str, Any]] = []
    skipped = 0
    for row in rows:
        period_end = _d(row.get("period_end"))
        if period_end is None:
            continue
        if period_end < XBRL_FROM:
            skipped += 1
            continue
        filing = _d(row.get("filing_date"))
        fmp_date = filing or _d(row.get("available_at"))
        currency = str(row.get("reported_currency") or "USD")
        for item in STATEMENT_ITEMS[statement]:
            unit = f"{currency}/shares" if item in PER_SHARE_ITEMS else currency
            obs = facts.observations(item, unit=unit, freq=freq, period_end=period_end,
                                     instant=statement in INSTANT_STATEMENTS)
            fmp_value = _num(row.get(item))
            res = classify(item, fmp_value, obs, freq=freq, period_end=period_end, fmp_date=fmp_date)
            records.append({
                "symbol": pick.symbol, "cik": pick.cik, "sector": pick.sector, "history": pick.history,
                "statement": statement, "item": item, "freq": freq,
                "fiscal_year": row.get("fiscal_year"), "fiscal_period": row.get("fiscal_period"),
                "period_end": period_end.isoformat(), "era": era_of(period_end.year),
                "filing_date": filing.isoformat() if filing else None,
                "filing_year": str(filing.year) if filing else "none",
                "quality": row.get("available_at_quality"), "class": res.cls, "restated": res.restated,
                "fmp_value": fmp_value,
                "sec_original": res.original.as_dict() if res.original else None,
                "sec_first_match": res.first_match.as_dict() if res.first_match else None,
                "sec_latest": res.latest.as_dict() if res.latest else None,
                "days_early": (res.first_match.filed - fmp_date).days
                if res.cls == LOOKAHEAD and res.first_match and fmp_date else None,
                "equals_latest": bool(res.latest and fmp_value is not None
                                      and _agree(abs(fmp_value) if item in ABS_ITEMS else fmp_value,
                                                 abs(res.latest.value) if item in ABS_ITEMS else res.latest.value)),
            })
    return records, skipped


# ── fetch and cache ──────────────────────────────────────────────────────────
def facts_path(ingest_dir: Path, cik: int) -> Path:
    return Path(ingest_dir) / f"CIK{cik:010d}.json.gz"


def read_manifest(ingest_dir: Path) -> dict[int, dict[str, Any]]:
    path = Path(ingest_dir) / "_manifest.jsonl"
    out: dict[int, dict[str, Any]] = {}
    if path.is_file():
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                rec = json.loads(line)
                if _cik(rec.get("cik")):
                    out[int(rec["cik"])] = rec
    return out


def _append_manifest(ingest_dir: Path, record: Mapping[str, Any]) -> None:
    with (Path(ingest_dir) / "_manifest.jsonl").open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(record, sort_keys=True) + "\n")


def start_ingest(ingest_dir: Path, picks: Sequence[Pick]) -> None:
    ingest_dir.mkdir(parents=True, exist_ok=True)
    meta = ingest_dir / "_ingest.json"
    if not meta.exists():
        _atomic_write(meta, json.dumps({
            "created_utc": datetime.now(UTC).isoformat(timespec="seconds"), "source": FACTS_URL,
            "user_agent": f"set via {UA_ENV} (value not recorded)", "min_interval_s": MIN_INTERVAL_S,
            "companies": [{"symbol": p.symbol, "cik": p.cik} for p in picks],
        }, indent=1, sort_keys=True).encode())


def fetch_tickers(ingest_dir: Path, client: SecClient) -> Path:
    path = Path(ingest_dir) / TICKERS_FILE
    if path.is_file():
        return path
    status, body = client.get(TICKERS_URL)
    if status != 200:
        raise FetchStopped(f"company_tickers.json: HTTP {status}; nothing else was requested")
    json.loads(body)  # must be JSON
    Path(ingest_dir).mkdir(parents=True, exist_ok=True)
    _atomic_write(path, gzip.compress(body, mtime=0))
    print(f"company_tickers.json: {len(body):,} bytes -> {path.name}")
    return path


def fetch_facts(picks: Sequence[Pick], ingest_dir: Path, client: SecClient) -> dict[str, int]:
    """Fetch the company facts not yet cached. Stops (FetchStopped) on 401/403/429, an unexpected
    status or body, a network error, or the request cap; everything fetched so far stays cached."""
    start_ingest(ingest_dir, picks)
    manifest = read_manifest(ingest_dir)
    todo = [p for p in {p.cik: p for p in picks}.values()
            if not facts_path(ingest_dir, p.cik).exists() and manifest.get(p.cik, {}).get("status") != 404]
    counts = Counter(cached=len({p.cik for p in picks}) - len(todo))
    for number, pick in enumerate(todo, 1):
        url = FACTS_URL.format(cik=pick.cik)
        status, body = client.get(url)
        record: dict[str, Any] = {"cik": pick.cik, "symbol": pick.symbol, "status": status, "url": url,
                                  "fetched_utc": datetime.now(UTC).isoformat(timespec="seconds")}
        if status == 200:
            try:
                payload = json.loads(body)
            except ValueError:
                raise FetchStopped(f"CIK{pick.cik:010d} ({pick.symbol}): HTTP 200 but the body is not JSON") from None
            if not isinstance(payload, dict) or "facts" not in payload:
                raise FetchStopped(f"CIK{pick.cik:010d} ({pick.symbol}): HTTP 200 but no 'facts' in the body")
            _atomic_write(facts_path(ingest_dir, pick.cik), gzip.compress(body, mtime=0))
            record |= {"bytes": len(body), "sha256": _sha256(body)}
            counts["fetched"] += 1
            counts["bytes"] += len(body)
        elif status == 404:
            counts["not_found"] += 1
        else:
            _append_manifest(ingest_dir, record)
            stop = "SEC refused or throttled the request" if status in STOP_STATUSES else "unexpected status"
            raise FetchStopped(f"CIK{pick.cik:010d} ({pick.symbol}): HTTP {status} ({stop}); stopped after "
                               f"{client.requests} request(s). Rerun later with --resume to continue.")
        _append_manifest(ingest_dir, record)
        print(f"[{number}/{len(todo)}] CIK{pick.cik:010d} {pick.symbol}: HTTP {status}"
              + (f", {len(body):,} bytes" if status == 200 else ""))
    return dict(counts)


def load_facts(ingest_dir: Path, cik: int) -> CompanyFacts | None:
    path = facts_path(ingest_dir, cik)
    if not path.is_file():
        return None
    with gzip.open(path, "rb") as fh:
        return CompanyFacts(json.load(fh))


def resolve_ingest(args: argparse.Namespace, *, create: bool) -> Path | None:
    root = Path(args.cache_root)
    if args.ingest:
        return root / f"ingest={args.ingest.removeprefix('ingest=')}"
    if args.resume:
        found = sorted(p for p in root.glob("ingest=*") if p.is_dir()) if root.is_dir() else []
        if found:
            return found[-1]
        if not create:
            return None
    if create:
        return root / f"ingest={datetime.now(UTC).strftime('%Y%m%dT%H%M%SZ')}"
    return None


# ── aggregation and report ───────────────────────────────────────────────────
def rates(counts: Mapping[str, int]) -> dict[str, Any]:
    comparable = sum(counts.get(c, 0) for c in COMPARABLE)

    def r(c: str) -> float | None:
        return round(counts.get(c, 0) / comparable, 4) if comparable else None

    return {"counts": {c: counts.get(c, 0) for c in CLASSES if counts.get(c, 0)}, "comparable": comparable,
            "ok_rate": r(OK), "lookahead_rate": r(LOOKAHEAD), "dated_rate": r(DATED), "split_rate": r(SPLIT),
            "other_rate": r(OTHER), "restated_periods": counts.get("_restated", 0)}


def group(records: Iterable[Mapping[str, Any]], key: str) -> dict[str, dict[str, Any]]:
    tallies: dict[str, Counter] = defaultdict(Counter)
    for rec in records:
        k = str(rec[key])
        tallies[k][rec["class"]] += 1
        if rec["class"] in COMPARABLE and rec["restated"]:
            tallies[k]["_restated"] += 1
    return {k: rates(v) for k, v in sorted(tallies.items())}


def verdict(filed_overall: Mapping[str, Any], filed_items: Mapping[str, Mapping[str, Any]]) -> dict[str, Any]:
    over = sorted(item for item, r in filed_items.items()
                  if r["comparable"] >= RULE["min_item_comparable"] and (r["lookahead_rate"] or 0) > RULE["item_max"])
    pooled = filed_overall.get("lookahead_rate") or 0.0
    if filed_overall["comparable"] < RULE["min_comparable"]:
        status = "INCONCLUSIVE"
    elif pooled > RULE["pooled_max"] or over:
        status = "LOOKAHEAD_MATERIAL"
    else:
        status = "LOOKAHEAD_IMMATERIAL"
    meaning = {
        "INCONCLUSIVE": [
            f"Fewer than {RULE['min_comparable']} comparable FILED comparisons: the sample cannot settle the "
            "question. Keep backtest_eligible = false and rerun with a larger --sample."],
        "LOOKAHEAD_MATERIAL": [
            "Keep backtest_eligible = false for the US statement builds: FMP serves values that were not "
            "public on the filing date the lake uses as available_at.",
            "Options, each a person's decision and each a new curator or build version, never an edit: "
            "(1) re-date restated periods to the SEC filing where FMP's value first appeared (needs SEC "
            "company facts as an approved dataset); (2) serve SEC first-filed values for the mapped core "
            "items instead of FMP's; (3) restrict eligibility to the items and eras below the rule.",
            *([f"Line items over the per-item limit: {', '.join(over)}."] if over else [])],
        "LOOKAHEAD_IMMATERIAL": [
            "Measured lookahead is within the pre-registered rule. A person may set backtest_eligible = true "
            "for the US statement builds, with an eligibility note citing this report.",
            "Still caveated: per-share values are split-adjusted (SPLIT_ADJUSTED rows), periods before 2008 "
            f"and the unmapped items ({', '.join(UNMAPPED_ITEMS)}) were not checked, and DEFINITION_OTHER rows "
            "are neither confirmed originals nor confirmed restatements."],
    }[status]
    if (filed_overall.get("other_rate") or 0) > RULE["other_caveat"]:
        meaning.append(f"DEFINITION_OTHER is {filed_overall['other_rate']:.1%} of comparable FILED rows: the "
                       "lookahead rate is a lower bound, since a restated value FMP re-defined would land there.")
    return {"status": status, "rule": RULE, "pooled_lookahead_rate": pooled, "items_over_limit": over,
            "backtest_eligible_meaning": meaning}


def summarise(records: Sequence[Mapping[str, Any]], *, meta: Mapping[str, Any]) -> dict[str, Any]:
    filed = [r for r in records if r["quality"] == "FILED"]
    filed_overall = group(({**r, "_all": "all"} for r in filed), "_all").get("all", rates({}))
    by_item = group(filed, "item")
    look = sorted((r for r in records if r["class"] == LOOKAHEAD), key=lambda r: (-(r["days_early"] or 0), r["symbol"]))
    other = [r for r in records if r["class"] == OTHER]
    dates: Counter = Counter()
    seen: set[tuple[Any, ...]] = set()
    for r in filed:
        key = (r["symbol"], r["statement"], r["freq"], r["period_end"])
        if key in seen or r["class"] not in COMPARABLE or not r["filing_date"]:
            continue
        seen.add(key)
        gap = (date.fromisoformat(r["filing_date"]) - date.fromisoformat(r["sec_original"]["filed"])).days
        dates["same_day" if gap == 0 else "within_3_days" if abs(gap) <= 3 else "fmp_later" if gap > 0 else "fmp_earlier"] += 1
    days = sorted(r["days_early"] for r in look if r["days_early"] is not None)
    return {
        **meta,
        "classes": {c: sum(1 for r in records if r["class"] == c) for c in CLASSES},
        "filed": {"overall": filed_overall, "by_item": by_item, "by_era": group(filed, "era"),
                  "by_filing_year": group(filed, "filing_year"), "by_freq": group(filed, "freq"),
                  "by_fiscal_period": group(filed, "fiscal_period"), "by_sector": group(filed, "sector"),
                  "by_symbol": group(filed, "symbol")},
        "all_qualities": {"by_quality": group(records, "quality"), "by_item": group(records, "item"),
                          "by_era": group(records, "era")},
        "filing_date_vs_sec_original": dict(dates),
        "lookahead_days_early": {"n": len(days), "median": days[len(days) // 2] if days else None,
                                 "max": days[-1] if days else None},
        "verdict": verdict(filed_overall, by_item),
        "lookahead_examples": look[:EXAMPLES],
        "other_examples": other[:EXAMPLES // 2],
    }


def _pct(x: float | None) -> str:
    return "" if x is None else f"{x:.1%}"


def _table(title: str, groups: Mapping[str, Mapping[str, Any]], label: str) -> list[str]:
    L = [f"### {title}", "", f"| {label} | Comparable | OK | Lookahead risk | Restated but dated | Split-adjusted "
         "| Definition/other | No SEC fact | Lookahead rate | Other rate | Restated periods |",
         "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for k, r in groups.items():
        c = r["counts"]
        L.append(f"| {k} | {r['comparable']} | {c.get(OK, 0)} | {c.get(LOOKAHEAD, 0)} | {c.get(DATED, 0)} | "
                 f"{c.get(SPLIT, 0)} | {c.get(OTHER, 0)} | {c.get(NO_SEC, 0)} | {_pct(r['lookahead_rate'])} | "
                 f"{_pct(r['other_rate'])} | {r['restated_periods']} |")
    return [*L, ""]


def _money(x: Any) -> str:
    return "" if x is None else f"{x:,.4g}" if abs(x) < 1000 else f"{x:,.0f}"


def render_md(s: Mapping[str, Any]) -> str:
    v, o = s["verdict"], s["filed"]["overall"]
    L = ["# E11-S1 — SEC EDGAR check of FMP's US statements: originals vs restatements", "",
         f"Generated {s['generated_utc']} by `scripts/backtest/sec_restatement_check.py`.", "",
         f"Command: `{s['command']}`", "",
         "## Inputs", "",
         *(f"- {st}: `{b['dataset']}` build `{b['build_id']}` (backtest_eligible "
           f"{b['approval'].get('backtest_eligible')})" for st, b in s["builds"].items()),
         f"- SEC company facts: `{s['ingest_dir']}` ({s['companies_with_facts']} of {s['companies']} companies "
         f"with facts; not found: {', '.join(s['companies_without_facts']) or 'none'})",
         f"- Sample: {s['companies']} companies, seed `{s['seed']}`; sectors {s['sample_sectors']}; "
         f"history {s['sample_history']}",
         f"- Rows ending before {XBRL_FROM} skipped (no XBRL original possible): {s['skipped_pre_xbrl']}",
         f"- Line items compared: {', '.join(SEC_TAGS)}; not mapped: {', '.join(UNMAPPED_ITEMS)}. "
         f"Agreement tolerance {AGREE_REL_TOL:.1%}.", "",
         "## Verdict (pre-registered rule)", "",
         f"**{v['status']}** — pooled lookahead rate on FILED rows {_pct(v['pooled_lookahead_rate'])} over "
         f"{o['comparable']} comparable comparisons. Rule: pooled <= {RULE['pooled_max']:.0%}, every line item "
         f"(>= {RULE['min_item_comparable']} comparisons) <= {RULE['item_max']:.0%}, at least "
         f"{RULE['min_comparable']} comparisons.", "",
         "### What it would mean for `backtest_eligible`", "",
         *(f"- {m}" for m in v["backtest_eligible_meaning"]),
         "- This script changes nothing: approval is a person editing governance/providers/fmp-datasets.toml.", "",
         "## Results (FILED rows)", "",
         f"All classes, all qualities: {s['classes']}.", "",
         f"FMP filing date vs SEC original filing (one per period): {s['filing_date_vs_sec_original']}.", "",
         f"Lookahead rows: FMP's value first public on SEC a median {s['lookahead_days_early']['median']} days "
         f"(max {s['lookahead_days_early']['max']}) after the lake's filing date.", "",
         *_table("Per line item", s["filed"]["by_item"], "Item"),
         *_table("Per era (period-end year)", s["filed"]["by_era"], "Era"),
         *_table("Per filing year (FMP filing date)", s["filed"]["by_filing_year"], "Filing year"),
         *_table("Per frequency", s["filed"]["by_freq"], "Freq"),
         *_table("Per fiscal period", s["filed"]["by_fiscal_period"], "Period"),
         *_table("Per sector", s["filed"]["by_sector"], "Sector"),
         *_table("Per company", s["filed"]["by_symbol"], "Symbol"),
         "## Examples: LOOKAHEAD_RISK (most days early first)", "",
         "| Symbol | Item | Freq | Period | Period end | Lake filing date | FMP | SEC original (filed, form) "
         "| SEC value FMP matches (filed, form) | Days early |",
         "|---|---|---|---|---|---|---:|---|---|---:|"]
    for r in s["lookahead_examples"]:
        so, sm = r["sec_original"], r["sec_first_match"]
        L.append(f"| {r['symbol']} | {r['item']} | {r['freq']} | {r['fiscal_period']} {r['fiscal_year']} | "
                 f"{r['period_end']} | {r['filing_date']} | {_money(r['fmp_value'])} | {_money(so['value'])} "
                 f"({so['filed']}, {so['form']}) | {_money(sm['value'])} ({sm['filed']}, {sm['form']}) | {r['days_early']} |")
    L += ["", "## Examples: DEFINITION_OTHER", "",
          "| Symbol | Item | Freq | Period | Period end | FMP | SEC original (tag) | SEC latest |",
          "|---|---|---|---|---|---:|---|---:|"]
    for r in s["other_examples"]:
        so, sl = r["sec_original"], r["sec_latest"] or {}
        L.append(f"| {r['symbol']} | {r['item']} | {r['freq']} | {r['fiscal_period']} {r['fiscal_year']} | "
                 f"{r['period_end']} | {_money(r['fmp_value'])} | {_money(so['value'])} ({so['tag']}) | "
                 f"{_money(sl.get('value'))} |")
    L += ["", "## Limits", "",
          "- Periods are matched by dates; a fact whose end is more than "
          f"{END_TOLERANCE_DAYS} days from FMP's period end is not compared.",
          "- FMP's Q4 rows and discrete Q2/Q3 cash-flow quarters are usually derived (SEC files the year and "
          "year-to-date figures), so they mostly land in NO_SEC_FACT.",
          "- A tag a filer used for a sub-total can make an original look different (DEFINITION_OTHER) or, "
          "rarely, look restated; the examples carry the tag so a person can check.",
          "- Only us-gaap facts in the reporting currency are read; IFRS filers show as NO_SEC_FACT.",
          "- FMP stamps a company's CURRENT CIK on every row. Where a company re-registered (a new holding "
          "company or domicile, e.g. BlackRock 2024, Bunge 2023), periods filed under the predecessor CIK show "
          "as NO_SEC_FACT, and the successor's comparatives as NO_SEC_ORIGINAL; see the per-company table.", ""]
    return "\n".join(L)


# ── commands ─────────────────────────────────────────────────────────────────
def _symbols(args: argparse.Namespace) -> list[str] | None:
    out: list[str] = []
    if args.symbols:
        out += [s.strip() for s in args.symbols.split(",") if s.strip()]
    if args.symbols_file:
        out += [ln.strip() for ln in Path(args.symbols_file).read_text(encoding="utf-8").splitlines()
                if ln.strip() and not ln.lstrip().startswith("#")]
    return out or None


def _inputs(args: argparse.Namespace, cik_map: Mapping[str, int]) -> tuple[dict[str, Build], list[Pick], list[str]]:
    builds = {st: open_build(st, Path(getattr(args, f"{st}_build"))) for st in DEFAULT_BUILDS}
    profiles_dir = Path(args.profiles_build) if args.profiles_build else latest_build(PROFILES_ROOT)
    profiles = load_profiles(profiles_dir)
    picks, problems = choose_sample(builds["income"], profiles, cik_map, n=args.sample, seed=args.seed,
                                    symbols=_symbols(args))
    if not picks:
        raise CheckError("the sample is empty: " + "; ".join(problems[:5]))
    return builds, picks, problems


def _freqs(args: argparse.Namespace) -> list[str]:
    freqs = [f.strip() for f in args.freq.split(",") if f.strip()]
    bad = [f for f in freqs if f not in FREQS]
    if bad or not freqs:
        raise CheckError(f"--freq takes {','.join(FREQS)}; got {args.freq!r}")
    return freqs


def lake_files(builds: Mapping[str, Build], picks: Sequence[Pick], freqs: Sequence[str]) -> list[Path]:
    return [b.path / file_rel(st, f, p.symbol) for p in picks for st, b in builds.items() for f in freqs
            if file_rel(st, f, p.symbol) in b.files]


def estimate(n: int, *, tickers: bool) -> dict[str, Any]:
    return {"requests": n + int(tickers), "min_seconds": round((n + int(tickers)) * MIN_INTERVAL_S, 1),
            "mb_uncompressed": {"low": n * EST_MB_LOW, "typical": n * EST_MB_TYPICAL, "high": n * EST_MB_HIGH},
            "mb_stored_gzip_typical": round(n * EST_MB_TYPICAL / EST_GZIP_RATIO, 1),
            "tickers_mb": EST_TICKERS_MB if tickers else 0.0}


def cmd_plan(args: argparse.Namespace) -> int:
    cik_map = load_cik_map(Path(args.cik_map)) if args.cik_map else {}
    builds, picks, problems = _inputs(args, cik_map)
    files = lake_files(builds, picks, _freqs(args))
    est = estimate(len({p.cik for p in picks}), tickers=args.fetch_tickers)
    print(f"Sample: {len(picks)} companies (seed {args.seed!r}) from income build {builds['income'].build_id}")
    for p in picks:
        print(f"  {p.symbol:<8} CIK{p.cik:010d}  {p.sector:<24} {p.history} ({p.annual_rows} annual rows)")
    for line in problems:
        print(f"  not used: {line}")
    print(f"Sectors: {dict(Counter(p.sector for p in picks).most_common())}")
    print(f"History: {dict(Counter(p.history for p in picks).most_common())}")
    print(f"Lake files to read: {len(files)} (evicted now: {len(eviction.find_evicted(files))})")
    print(f"Requests: {est['requests']} ({len({p.cik for p in picks})} companyfacts"
          f"{' + 1 company_tickers.json' if args.fetch_tickers else ''}), paced <= {1 / MIN_INTERVAL_S:g}/s, "
          f">= {est['min_seconds']} s")
    mb = est["mb_uncompressed"]
    print(f"Data [ESTIMATE]: ~{mb['typical']:.0f} MB uncompressed (range {mb['low']:.0f}-{mb['high']:.0f} MB), "
          f"stored gzip ~{est['mb_stored_gzip_typical']} MB under {Path(args.cache_root)}/ingest=<ts>/")
    print("Run: python scripts/backtest/sec_restatement_check.py run --fetch  (needs SEC_USER_AGENT)")
    return 0


def cmd_run(args: argparse.Namespace, *, opener: Opener | None, sleep: Callable[[float], Any],
            clock: Callable[[], float]) -> int:
    freqs = _freqs(args)
    if not args.fetch:
        ingest_dir = resolve_ingest(args, create=False)
        if ingest_dir is None or not ingest_dir.is_dir():
            raise CheckError(f"no cached SEC company facts ({ingest_dir or Path(args.cache_root) / 'ingest=<ts>'}); "
                             "nothing was fetched. Rerun with --fetch, with SEC_USER_AGENT set (environment or "
                             ".env), or name an existing cache with --resume / --ingest.")
        client = None
    else:
        ua = user_agent(Path(args.env_file) if args.env_file else None)  # refuses before anything is read or sent
        ingest_dir = resolve_ingest(args, create=True)
        client = SecClient(ua, opener=opener, sleep=sleep, clock=clock)
    assert ingest_dir is not None
    cik_map: dict[str, int] = {}
    if args.cik_map:
        cik_map = load_cik_map(Path(args.cik_map))
    elif (ingest_dir / TICKERS_FILE).is_file():
        cik_map = load_cik_map(ingest_dir / TICKERS_FILE)
    elif args.fetch_tickers:
        if client is None:
            raise CheckError("--fetch-tickers needs --fetch")
        cik_map = load_cik_map(fetch_tickers(ingest_dir, client))
    builds, picks, problems = _inputs(args, cik_map)
    ciks = {p.cik for p in picks}
    if client is not None:
        client.max_requests = client.requests + (args.max_requests or len(ciks) + 1)
        try:
            counts = fetch_facts(picks, ingest_dir, client)
        except FetchStopped as exc:
            print(f"STOPPED: {client.redact(exc)}", file=sys.stderr)
            return 2
        print(f"Fetch: {counts}, {client.requests} request(s) this run -> {ingest_dir}")
    else:
        manifest = read_manifest(ingest_dir)
        missing = [p.symbol for p in picks
                   if not facts_path(ingest_dir, p.cik).exists() and manifest.get(p.cik, {}).get("status") != 404]
        if missing:
            raise CheckError(f"{len(missing)} of {len(picks)} sampled companies have no cached company facts in "
                             f"{ingest_dir} ({', '.join(missing[:10])}); nothing was fetched. Rerun with --fetch "
                             "and SEC_USER_AGENT set to complete the cache.")
    eviction.require_local([*lake_files(builds, picks, freqs),
                            *(facts_path(ingest_dir, c) for c in ciks if facts_path(ingest_dir, c).exists())],
                           root=DATA, download_flag="--hydrate")
    records: list[dict[str, Any]] = []
    skipped, without, cik_conflicts = 0, [], []
    for pick in picks:
        facts = load_facts(ingest_dir, pick.cik)
        if facts is None:
            without.append(pick.symbol)
            continue
        for statement, build in builds.items():
            for freq in freqs:
                rows = read_rows(build, file_rel(statement, freq, pick.symbol))
                if rows and statement == "income" and freq == freqs[0]:
                    their = _cik((json.loads(rows[-1].get("extra") or "{}")).get("cik"))
                    if their and their != pick.cik:
                        cik_conflicts.append(f"{pick.symbol}: FMP rows say CIK {their}, mapped {pick.cik}")
                recs, n_skipped = compare_rows(pick, statement, freq, rows, facts)
                records += recs
                skipped += n_skipped
    meta = {
        "generated_utc": datetime.now(UTC).isoformat(timespec="seconds"),
        "command": "python scripts/backtest/sec_restatement_check.py "
                   + " ".join(a.replace(f"{_REPO}{os.sep}", "") for a in args.argv),
        "builds": {st: {"dataset": b.dataset, "build_id": b.build_id, "approval": dict(b.approval)}
                   for st, b in builds.items()},
        "ingest_dir": str(ingest_dir.relative_to(_REPO)) if ingest_dir.is_relative_to(_REPO) else str(ingest_dir),
        "seed": args.seed, "freqs": freqs, "companies": len(picks), "companies_with_facts": len(picks) - len(without),
        "companies_without_facts": without, "sample": [vars(p) for p in picks], "sample_problems": problems,
        "sample_sectors": dict(Counter(p.sector for p in picks).most_common()),
        "sample_history": dict(Counter(p.history for p in picks).most_common()),
        "skipped_pre_xbrl": skipped, "cik_conflicts": cik_conflicts, "records": len(records),
        "tags": SEC_TAGS, "unmapped_items": list(UNMAPPED_ITEMS), "agree_rel_tol": AGREE_REL_TOL,
    }
    summary = summarise(records, meta=meta)
    out = Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    (out / f"{REPORT_STEM}.json").write_text(json.dumps(summary, indent=1, default=str) + "\n", encoding="utf-8")
    (out / f"{REPORT_STEM}.md").write_text(render_md(summary), encoding="utf-8")
    if args.records_out:
        with gzip.open(args.records_out, "wt", encoding="utf-8") as fh:
            for rec in records:
                fh.write(json.dumps(rec, default=str) + "\n")
    print(f"Verdict: {summary['verdict']['status']} (pooled FILED lookahead rate "
          f"{_pct(summary['verdict']['pooled_lookahead_rate'])}, {summary['filed']['overall']['comparable']} comparable)")
    print(f"wrote {out / (REPORT_STEM + '.md')} and .json")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="command", required=True)
    for name in ("plan", "run"):
        s = sub.add_parser(name)
        s.add_argument("--sample", type=int, default=DEFAULT_SAMPLE, help="companies in the default sample")
        s.add_argument("--seed", default=SEED)
        s.add_argument("--symbols", help="A,B,C instead of the stratified sample")
        s.add_argument("--symbols-file")
        s.add_argument("--cik-map", help="local SYMBOL->CIK map (company_tickers.json, plain or .gz, or SYMBOL,CIK lines)")
        s.add_argument("--fetch-tickers", action="store_true", help="also fetch SEC company_tickers.json (1 request)")
        s.add_argument("--freq", default=",".join(FREQS))
        for st, path in DEFAULT_BUILDS.items():
            s.add_argument(f"--{st}-build", default=str(path))
        s.add_argument("--profiles-build", help="default: the newest build under lake/reference/fmp_profiles")
        s.add_argument("--cache-root", default=str(CACHE_ROOT))
        s.add_argument("--hydrate", action="store_true", help="download iCloud-evicted files this job needs, per file")
        if name == "run":
            s.add_argument("--fetch", action="store_true", help="allow requests to SEC (needs SEC_USER_AGENT)")
            s.add_argument("--resume", action="store_true", help="use the latest cache ingest")
            s.add_argument("--ingest", help="use (or resume) cache ingest=<timestamp>")
            s.add_argument("--max-requests", type=int, help="hard cap (default: companies to fetch + 1)")
            s.add_argument("--env-file", default=str(ENV_FILE), help="where SEC_USER_AGENT may be read (with --fetch)")
            s.add_argument("--out-dir", default=str(EVIDENCE))
            s.add_argument("--records-out", help="also write every comparison as JSON lines (.gz)")
    return p


def main(argv: Sequence[str] | None = None, *, opener: Opener | None = None,
         sleep: Callable[[float], Any] = time.sleep, clock: Callable[[], float] = time.monotonic) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    args = build_parser().parse_args(argv)
    args.argv = argv
    eviction.allow_downloads(args.hydrate)
    try:
        if args.command == "plan":
            return cmd_plan(args)
        return cmd_run(args, opener=opener, sleep=sleep, clock=clock)
    except ProviderError as exc:  # CheckError, EvictedFilesError, ProviderConfigError
        print(f"REFUSED: {exc}", file=sys.stderr)
        return 1
    finally:
        eviction.allow_downloads(False)


if __name__ == "__main__":
    raise SystemExit(main())
