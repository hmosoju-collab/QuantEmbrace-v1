#!/usr/bin/env python3
"""FMP Ultimate — controlled API verification probe (discovery only, read-only).

Implements docs/fmp/05a-fmp-api-verification-plan.md. It makes a small, paced,
budget-capped set of GET requests against the FMP stable API, saves every
response verbatim, and records what came back. It is NOT a backfill.

    python scripts/backtest/probe_fmp_api.py --dry-run          # print the catalog, no network, no key
    python scripts/backtest/probe_fmp_api.py --self-test        # offline checks with a fake transport
    python scripts/backtest/probe_fmp_api.py probe              # the real run (needs the key)
    python scripts/backtest/probe_fmp_api.py probe --steps 0,1  # step 0 always runs (symbol resolution)
    python scripts/backtest/probe_fmp_api.py crosscheck --run backtest-data/raw/fmp_probe/ingest=<stamp>

Guardrails (plan section 2), enforced in code:
    * at most MAX_CALLS requests and MAX_BYTES decoded bytes per run (hard stop, never raised)
    * one request at a time, MIN_INTERVAL_S apart (the step-7 burst is the only exception)
    * one retry on 5xx / timeout after 5 s; no retry on 4xx; the run stops on the first 429
    * writes ONLY under backtest-data/raw/fmp_probe/ingest=<UTC stamp>/
    * redirects are refused, and requests go to financialmodelingprep.com only

Credential handling (plan section 3):
    * the key is read from the environment or .env as FMP_PROVIDER_API_KEY
    * it is never printed, never logged, never written; saved params never include it
    * header auth is preferred; query auth is the fallback
    * after the run every output file is searched for the key string (must be 0 matches)

The `probe` command uses only the standard library; its transport, redaction and
key loading live in services/backtesting/providers (story E09-S1). `crosscheck`
needs pandas + pyarrow and reads (never writes) the existing lake. Before it opens
a lake file it runs the shared iCloud-eviction check (services/backtesting/eviction.py,
story E17-S3): evicted files are listed and the command stops, unless --hydrate
was passed, which downloads exactly those files.

The auto-assigned class is PROVISIONAL: class 1 means "HTTP 200, non-empty, rows
match the symbol, core fields populated". Whether the depth matches what FMP
claims is a human judgement made when writing the results document.

Backtest/research only. No broker. No paper/live state. No AWS. Advisory.
"""

from __future__ import annotations

import argparse
from collections import Counter
import csv
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
import hashlib
import io
import json
from pathlib import Path
import re
import statistics
import sys
import tempfile
import time
from typing import Any

_REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_REPO / "services"))

# Shared provider plumbing (ADR-048, story E09-S1). Standard library only.
from backtesting.eviction import EvictedFilesError, require_local  # noqa: E402
from backtesting.providers import fmp as fmp_provider  # noqa: E402
from backtesting.providers.base import ProviderConfigError, ProviderStop  # noqa: E402
from backtesting.providers.credentials import Redactor  # noqa: E402
from backtesting.providers.transport import RawResponse  # noqa: E402

# ── fixed configuration ───────────────────────────────────────────────────────
OUT_ROOT = _REPO / "backtest-data" / "raw" / "fmp_probe"
EQUITY_MASTER = _REPO / "backtest-data" / "reference" / "symbol_map" / "equity_l.csv"
CA_LEDGER = _REPO / "governance" / "corporate_actions" / "nse-ca-v1.json"
NSE_LAKE_V2 = _REPO / "backtest-data" / "lake_v2" / "nse-cal-v1"
LEGACY_LAKE = _REPO / "backtest-data" / "lake"
CALENDAR_VERSION = "v1"

MAX_CALLS = 450
MAX_BYTES = 300 * 1024 * 1024
MIN_INTERVAL_S = 0.5
DEFAULT_CAP = 25 * 1024 * 1024  # per ordinary response
BULK_CAP = 100 * 1024 * 1024  # per bulk response
TIMEOUT_S = 45
RETRY_WAIT_S = 5
BURST_CALLS = 40
BURST_INTERVAL_S = 0.25
HISTORY_START = "1990-01-01"

CLASS_OK = "1_CONFIRMED_PROVISIONAL"
CLASS_RESTRICTED = "2_WORKING_WITH_RESTRICTIONS"
CLASS_NO_DATA = "3_NO_DATA_FOR_SYMBOL"
CLASS_INACCESSIBLE = "4_INACCESSIBLE_UNDER_ENTITLEMENT"
CLASS_UNVERIFIED = "5_NOT_YET_VERIFIED"

ENTITLEMENT_RE = re.compile(
    r"subscription|current plan|your plan|upgrade|exclusive endpoint|special endpoint|"
    r"premium|not available under|legacy endpoint",
    re.IGNORECASE,
)
HEADER_KEEP_RE = re.compile(
    r"^(content-type|content-encoding|content-length|retry-after)$|rate|limit|quota|usage|bandwidth",
    re.IGNORECASE,
)

# Our symbols; ISINs are read from equity_l.csv at run time and resolved through FMP.
INDIA_NAMES = ["RELIANCE", "INFY", "TCS", "PERSISTENT", "COFORGE", "HDFCBANK", "20MICRONS"]
INDIA_SUBSET = ["RELIANCE", "20MICRONS"]  # for endpoints tested on a subset
INDIA_QUARTERLY = ["RELIANCE", "INFY", "20MICRONS"]
US_NAMES = ["AAPL", "MSFT", "JPM", "SPY", "IBM", "META"]
US_COMPANIES = ["AAPL", "MSFT", "JPM", "IBM", "META"]  # SPY is an ETF: no statements
US_QUARTERLY = ["AAPL", "JPM", "IBM"]
INDIA_ETF_QUERY = "NIFTYBEES"
# Non-equity symbols are FMP's own naming as recalled; an empty result is recorded, not assumed away.
FOREX_SYMBOL = "USDINR"
COMMODITY_SYMBOL = "GCUSD"


# A guardrail was hit; the run ends and reports. Same type the transport raises.
StopRun = ProviderStop


# ── credential ────────────────────────────────────────────────────────────────
def load_key(env_path: Path) -> str:
    try:
        return fmp_provider.load_key(env_path)
    except ProviderConfigError as exc:
        raise SystemExit(str(exc)) from None


# ── probes ────────────────────────────────────────────────────────────────────
@dataclass
class Probe:
    step: int
    path: str
    params: dict[str, Any] = field(default_factory=dict)
    market: str = "GLOBAL"  # IN | US | GLOBAL
    role: str = ""
    symbol: str | None = None  # the FMP symbol the rows should belong to
    kind: str = ""  # statement | eod | intraday | quote | bulk | ""
    core: tuple[str, ...] = ()  # fields that must be mostly non-null
    cap: int = DEFAULT_CAP
    paced: bool = True

    def label(self) -> str:
        shown = {k: v for k, v in self.params.items() if k != "apikey"}
        return f"{self.path} {json.dumps(shown, sort_keys=True)}"


def _parse_day(value: Any) -> date | None:
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def _is_null(value: Any) -> bool:
    return value is None or value == ""


def analyze_body(resp: RawResponse, probe: Probe, india_suffixes: tuple[str, ...]) -> dict[str, Any]:
    """Describe a response without interpreting it. Never raises on odd payloads."""
    out: dict[str, Any] = {"shape": "empty", "n": 0}
    if not resp.body:
        return out
    text = resp.body.decode("utf-8", errors="replace")
    stripped = text.lstrip()

    def is_india(sym: Any) -> bool:
        return bool(india_suffixes) and isinstance(sym, str) and sym.endswith(india_suffixes)

    looks_json = stripped[:1] in ("[", "{")
    if not looks_json or resp.truncated:
        # CSV (bulk endpoints) or a truncated payload: count rows, never parse partial JSON.
        if looks_json:
            return {"shape": "truncated_json", "n": None}
        reader = csv.reader(io.StringIO(text))
        header = next(reader, [])
        cols = [c.strip().strip('"') for c in header]
        sym_idx = cols.index("symbol") if "symbol" in cols else None
        n = india = 0
        for row in reader:
            if not row:
                continue
            n += 1
            if sym_idx is not None and sym_idx < len(row) and is_india(row[sym_idx].strip('"')):
                india += 1
        if resp.truncated and n:
            n -= 1  # the last row may be cut
        shape = "csv" if len(cols) > 1 else "text"
        return {"shape": shape, "n": n, "fields": cols[:80], "india_rows": india}

    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return {"shape": "unparseable", "n": None}

    if isinstance(data, dict):
        for k in ("Error Message", "error", "message", "Information"):
            if isinstance(data.get(k), str):
                return {"shape": "error_object", "n": 0, "error_text": data[k][:300]}
        records: list[Any] = [data]
        out["shape"] = "object"
    elif isinstance(data, list):
        records = data
        out["shape"] = "list"
    else:
        return {"shape": type(data).__name__, "n": 1}

    out["n"] = len(records)
    rows = [r for r in records if isinstance(r, dict)]
    if not rows:
        return out
    sample = rows[:5000]
    fields: dict[str, int] = {}
    for r in sample:
        for k, v in r.items():
            fields.setdefault(k, 0)
            if _is_null(v):
                fields[k] += 1
    out["fields"] = list(fields)[:120]
    out["null_rate"] = {k: round(c / len(sample), 3) for k, c in fields.items() if c}
    out["all_null"] = all(c == len(sample) for c in fields.values())

    if "symbol" in fields:
        symbols = [r.get("symbol") for r in rows]
        out["symbols_sample"] = sorted({s for s in symbols[:5000] if isinstance(s, str)})[:6]
        out["india_rows"] = sum(1 for s in symbols if is_india(s))
        if probe.symbol:
            out["symbol_match"] = round(sum(1 for s in symbols if s == probe.symbol) / len(symbols), 3)
    for name, keys in (("currencies", ("currency", "reportedCurrency")), ("exchanges", ("exchange", "exchangeShortName"))):
        seen = {r.get(k) for r in sample for k in keys if isinstance(r.get(k), str)}
        if seen:
            out[name] = sorted(seen)[:8]

    date_key = next((k for k in ("date", "filingDate", "publishedDate", "acceptedDate") if k in fields), None)
    if date_key:
        days = [d for d in (_parse_day(r.get(date_key)) for r in rows) if d]
        if days:
            out["date_field"] = date_key
            out["first_date"], out["last_date"] = min(days).isoformat(), max(days).isoformat()
            out["distinct_dates"] = len(set(days))
        times = sorted({str(r.get(date_key))[11:16] for r in sample if len(str(r.get(date_key))) >= 16})
        if times:
            out["time_of_day_range"] = [times[0], times[-1]]  # reviewer infers the timezone from this

    first = rows[0]
    if isinstance(first.get("timestamp"), (int, float)) and first["timestamp"] > 1e9:
        out["quote_age_s"] = round(time.time() - float(first["timestamp"]), 1)

    if probe.kind == "statement":
        out["pit"] = _pit_stats(rows)
    return out


def _pit_stats(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Point-in-time evidence on statement rows: is there a usable publication date?"""
    n = len(rows)
    filing_key = next((k for k in ("filingDate", "fillingDate") if any(k in r for r in rows)), None)
    filed = [(_parse_day(r.get("date")), _parse_day(r.get(filing_key))) for r in rows] if filing_key else []
    pairs = [(p, f) for p, f in filed if p and f]
    lags = [(f - p).days for p, f in pairs]
    accepted = [str(r.get("acceptedDate")) for r in rows if not _is_null(r.get("acceptedDate"))]
    tz_re = re.compile(r"(Z|[+-]\d{2}:?\d{2})$")
    years = sorted({str(y) for y in (r.get("fiscalYear") or r.get("calendarYear") for r in rows) if y})
    return {
        "rows": n,
        "filing_field": filing_key,
        "filing_present_rate": round(len(pairs) / n, 3) if n else None,
        "filing_equals_period_end_rate": round(sum(1 for x in lags if x == 0) / len(lags), 3) if lags else None,
        "filing_lag_days_median": statistics.median(lags) if lags else None,
        "filing_lag_days_min": min(lags) if lags else None,
        "filing_lag_days_max": max(lags) if lags else None,
        "accepted_present_rate": round(len(accepted) / n, 3) if n else None,
        "accepted_has_time_rate": round(sum(1 for a in accepted if len(a) > 10) / len(accepted), 3) if accepted else None,
        "accepted_has_tz_rate": round(sum(1 for a in accepted if tz_re.search(a)) / len(accepted), 3) if accepted else None,
        "fiscal_year_range": [years[0], years[-1]] if years else None,
    }


def classify(resp: RawResponse, analysis: dict[str, Any], probe: Probe) -> tuple[str, str]:
    """Plan section 8. Returns (class, note). An empty 200 is never coverage."""
    if resp.error:
        return CLASS_UNVERIFIED, f"transport: {resp.error}"
    status = resp.status
    if status in (401, 402, 403):
        return CLASS_INACCESSIBLE, f"HTTP {status}"
    if status != 200:
        return CLASS_UNVERIFIED, f"HTTP {status}" + (" (path may be wrong)" if status == 404 else "")
    if analysis.get("shape") == "error_object":
        text = analysis.get("error_text", "")
        if ENTITLEMENT_RE.search(text):
            return CLASS_INACCESSIBLE, "200 with plan/subscription error body"
        return CLASS_UNVERIFIED, "200 with an error body (not about entitlement)"
    if analysis.get("shape") in ("unparseable", "empty") and not resp.truncated:
        return (CLASS_NO_DATA, "empty body") if not resp.body else (CLASS_UNVERIFIED, "unparseable body")
    if resp.truncated:
        return CLASS_RESTRICTED, "response truncated at the probe's byte cap (data present)"
    if not analysis.get("n"):
        return CLASS_NO_DATA, "HTTP 200 with zero records"
    if analysis.get("all_null"):
        return CLASS_NO_DATA, "records present but every field null"
    if probe.symbol and analysis.get("symbol_match", 1) < 1:
        return CLASS_RESTRICTED, f"only {analysis['symbol_match']:.0%} of rows are for {probe.symbol}"
    nulls = analysis.get("null_rate", {})
    missing = [f for f in probe.core if f not in analysis.get("fields", [])]
    sparse = [f for f in probe.core if nulls.get(f, 0) > 0.5]
    if missing or sparse:
        return CLASS_RESTRICTED, f"core fields missing={missing} >50% null={sparse}"
    return CLASS_OK, "non-empty; depth to be judged by a reviewer"


# ── runner ────────────────────────────────────────────────────────────────────
class Runner:
    def __init__(self, transport: Any, out_dir: Path, redact: Redactor, *, sleep: Any = time.sleep,
                 max_calls: int = MAX_CALLS, max_bytes: int = MAX_BYTES):
        self.transport = transport
        self.out_dir = out_dir
        self.redact = redact
        self.sleep = sleep
        self.max_calls = max_calls
        self.max_bytes = max_bytes
        self.calls = 0
        self.bytes = 0
        self.wire_bytes = 0
        self.seq = 0
        self.records: list[dict[str, Any]] = []
        self.india_suffixes: tuple[str, ...] = ()
        self._last = 0.0
        (out_dir / "bodies").mkdir(parents=True, exist_ok=False)
        self._manifest = open(out_dir / "_manifest.jsonl", "x", encoding="utf-8")

    def close(self) -> None:
        self._manifest.close()

    def _one_request(self, probe: Probe) -> RawResponse:
        if self.calls >= self.max_calls:
            raise StopRun(f"call budget reached ({self.max_calls})")
        remaining = self.max_bytes - self.bytes
        if remaining <= 0:
            raise StopRun(f"byte budget reached ({self.max_bytes})")
        if probe.paced:
            wait = MIN_INTERVAL_S - (time.monotonic() - self._last)
            if wait > 0:
                self.sleep(wait)
        resp = self.transport.get(probe.path, dict(probe.params), min(probe.cap, remaining))
        self._last = time.monotonic()
        self.calls += 1
        self.bytes += len(resp.body)
        self.wire_bytes += resp.wire_bytes
        return resp

    def run(self, probe: Probe) -> tuple[dict[str, Any], Any]:
        """Execute one probe (with the single permitted retry), persist it, return (record, parsed)."""
        attempts = 1
        resp = self._one_request(probe)
        if resp.error or (resp.status is not None and resp.status >= 500):
            self.sleep(RETRY_WAIT_S)
            attempts = 2
            resp = self._one_request(probe)

        self.seq += 1
        analysis = analyze_body(resp, probe, self.india_suffixes)
        klass, note = classify(resp, analysis, probe)
        ext = "csv" if analysis.get("shape") in ("csv", "text") else "json"
        slug = re.sub(r"[^A-Za-z0-9]+", "-", probe.path).strip("-")[:60]
        body_file = f"bodies/{self.seq:04d}_{slug}.{ext}"
        key_echoed = False
        if resp.body:
            saved, key_echoed = self.redact.scrub(resp.body)
            (self.out_dir / body_file).write_bytes(saved)
        record = {
            "seq": self.seq,
            "ts_utc": datetime.now(UTC).isoformat(timespec="seconds"),
            "step": probe.step,
            "path": probe.path,
            "params": {k: v for k, v in probe.params.items() if k != "apikey"},
            "market": probe.market,
            "role": probe.role,
            "symbol": probe.symbol,
            "status": resp.status,
            "attempts": attempts,
            "elapsed_s": round(resp.elapsed_s, 3),
            "wire_bytes": resp.wire_bytes,
            "body_bytes": len(resp.body),
            "truncated": resp.truncated,
            "sha256": hashlib.sha256(resp.body).hexdigest() if resp.body else None,
            "body_file": body_file if resp.body else None,
            "key_echoed_and_scrubbed": key_echoed,
            "headers": {k: v for k, v in resp.headers.items() if HEADER_KEEP_RE.search(k)},
            "analysis": analysis,
            "auto_class": klass,
            "note": note,
        }
        line = self.redact(json.dumps(record, sort_keys=True, default=str))
        self._manifest.write(line + "\n")
        self._manifest.flush()
        self.records.append(json.loads(line))
        print(self.redact(f"  [{self.seq:03d}] {resp.status} {klass[:1]} n={analysis.get('n')} "
                          f"{len(resp.body) / 1024:8.1f} KB  {probe.label()}"))
        if resp.status == 429:
            raise StopRun("HTTP 429 received — stopping as the plan requires")

        parsed = None
        if resp.body and not resp.truncated and analysis.get("shape") in ("list", "object"):
            parsed = json.loads(resp.body.decode("utf-8", errors="replace"))
        return record, parsed


# ── step 0: access check and symbol resolution ────────────────────────────────
def read_isins(names: list[str]) -> dict[str, str]:
    out: dict[str, str] = {}
    with open(EQUITY_MASTER, encoding="utf-8", errors="replace", newline="") as fh:
        reader = csv.reader(fh)
        header = [h.strip().upper() for h in next(reader)]
        s_idx, i_idx = header.index("SYMBOL"), header.index("ISIN NUMBER")
        for row in reader:
            if len(row) > i_idx and row[s_idx].strip() in names:
                out[row[s_idx].strip()] = row[i_idx].strip()
    return out


def all_master_isins_and_symbols() -> tuple[set[str], set[str]]:
    isins: set[str] = set()
    symbols: set[str] = set()
    with open(EQUITY_MASTER, encoding="utf-8", errors="replace", newline="") as fh:
        reader = csv.reader(fh)
        header = [h.strip().upper() for h in next(reader)]
        s_idx, i_idx = header.index("SYMBOL"), header.index("ISIN NUMBER")
        for row in reader:
            if len(row) > i_idx:
                symbols.add(row[s_idx].strip())
                isins.add(row[i_idx].strip())
    return isins, symbols


def india_venue(rec: dict[str, Any]) -> str | None:
    """NSE / BSE / None from whatever exchange fields a record carries (no suffix assumptions)."""
    code = str(rec.get("exchange") or rec.get("exchangeShortName") or "").upper()
    full = str(rec.get("exchangeFullName") or rec.get("stockExchange") or "").upper()
    if code in ("NSE", "NSI") or "NATIONAL STOCK EXCHANGE OF INDIA" in full:
        return "NSE"
    if code in ("BSE", "BOM") or "BOMBAY" in full or full.startswith("BSE"):
        return "BSE"
    return None


def lake_symbols_missing_from_master(master_symbols: set[str], limit: int = 3) -> list[str]:
    """Names of lake symbols not in today's EQUITY_L (delisted/renamed candidates). Directory names only."""
    base = LEGACY_LAKE / "ohlcv" / "market=NSE" / "segment=EQ"
    if not base.is_dir():
        return []
    picked = []
    for entry in sorted(p.name for p in base.iterdir() if p.name.startswith("symbol=")):
        sym = entry.split("=", 1)[1]
        if sym in master_symbols:
            continue
        years = {p.name for p in (base / entry / "interval=1d").glob("year=*")}
        if years & {"year=2019", "year=2020", "year=2021"} and "year=2026" not in years:
            picked.append(sym)
            if len(picked) == limit:
                break
    return picked


def resolve(runner: Runner, key: str) -> dict[str, Any]:
    """Step 0. Establishes the auth style and maps our symbols to FMP's. Mutates runner.transport.auth."""
    res: dict[str, Any] = {"auth": None, "india": {}, "notes": []}

    def p(path: str, **kw: Any) -> Probe:
        params = kw.pop("params", {})
        return Probe(step=0, path=path, params=params, **kw)

    # auth style
    runner.transport.auth = "header"
    rec, _ = runner.run(p("profile", params={"symbol": "AAPL"}, market="US", role="auth-check:header", symbol="AAPL"))
    if rec["auto_class"] != CLASS_OK:
        runner.transport.auth = "query"
        rec, _ = runner.run(p("profile", params={"symbol": "AAPL"}, market="US", role="auth-check:query", symbol="AAPL"))
        if rec["auto_class"] != CLASS_OK:
            raise StopRun(f"key did not work with header or query auth (HTTP {rec['status']}: {rec['note']})")
    res["auth"] = runner.transport.auth

    runner.run(p("available-exchanges", role="reference"))
    runner.run(p("available-countries", role="reference"))

    # ISIN -> FMP symbols
    isins = read_isins(INDIA_NAMES)
    for name in INDIA_NAMES:
        entry: dict[str, Any] = {"our_symbol": name, "isin": isins.get(name), "nse": None, "bse": None,
                                 "candidates": [], "resolved_by": None}
        res["india"][name] = entry
        if not entry["isin"]:
            res["notes"].append(f"{name}: no ISIN in equity_l.csv")
            continue
        _, found = runner.run(p("search-isin", params={"isin": entry["isin"]}, market="IN", role=f"resolve:{name}"))
        cands = [c for c in (found or []) if isinstance(c, dict) and c.get("symbol")]
        entry["resolved_by"] = "search-isin" if cands else None
        if not cands:
            _, found = runner.run(p("search-symbol", params={"query": name}, market="IN", role=f"resolve-fallback:{name}"))
            cands = [c for c in (found or []) if isinstance(c, dict) and c.get("symbol")]
            entry["resolved_by"] = "search-symbol" if cands else None
        for cand in cands[:6]:
            venue = india_venue(cand)
            info = {"symbol": cand["symbol"], "venue": venue,
                    "exchange": cand.get("exchange") or cand.get("exchangeShortName"),
                    "exchangeFullName": cand.get("exchangeFullName")}
            entry["candidates"].append(info)
        # If the search rows carry no exchange field, ask the profile (at most 3 per name).
        if entry["candidates"] and not any(c["venue"] for c in entry["candidates"]):
            for info in entry["candidates"][:3]:
                _, prof = runner.run(p("profile", params={"symbol": info["symbol"]}, market="IN",
                                       role=f"resolve-profile:{name}", symbol=info["symbol"]))
                row = prof[0] if isinstance(prof, list) and prof else (prof if isinstance(prof, dict) else {})
                info["venue"] = india_venue(row)
                info["exchange"] = row.get("exchange")
                info["exchangeFullName"] = row.get("exchangeFullName")
                info["profile_isin"] = row.get("isin")
        for info in entry["candidates"]:
            if info["venue"] == "NSE" and not entry["nse"]:
                entry["nse"] = info["symbol"]
            if info["venue"] == "BSE" and not entry["bse"]:
                entry["bse"] = info["symbol"]

    resolved = [s for e in res["india"].values() for s in (e["nse"], e["bse"]) if s]
    suffixes = sorted({"." + s.rsplit(".", 1)[1] for s in resolved if "." in s})
    res["india_suffixes"] = suffixes
    runner.india_suffixes = tuple(suffixes)
    venue_codes = {"NSE": None, "BSE": None}
    for e in res["india"].values():
        for c in e["candidates"]:
            if c["venue"] in venue_codes and c.get("exchange") and not venue_codes[c["venue"]]:
                venue_codes[c["venue"]] = c["exchange"]
    res["exchange_codes"] = {"NSE": venue_codes["NSE"] or "NSE", "BSE": venue_codes["BSE"] or "BSE", "US": "NYSE"}

    for q in ("RELIANCE", "INFY"):
        runner.run(p("search-symbol", params={"query": q}, market="IN", role="ambiguity"))
        runner.run(p("search-name", params={"query": q}, market="IN", role="ambiguity"))

    runner.run(p("stock-list", role="reference"))
    runner.run(p("financial-statement-symbol-list", role="reference"))
    _, delisted = runner.run(p("delisted-companies", params={"page": 0, "limit": 100}, role="reference"))
    runner.run(p("symbol-change", role="reference"))
    res["us_delisted"] = next(
        (d["symbol"] for d in (delisted or []) if isinstance(d, dict) and isinstance(d.get("symbol"), str)
         and "." not in d["symbol"] and str(d.get("exchange", "")).upper() in ("NYSE", "NASDAQ", "AMEX")), None)

    for venue in ("NSE", "BSE", "US"):
        code = res["exchange_codes"][venue]
        runner.run(p("exchange-market-hours", params={"exchange": code}, market="US" if venue == "US" else "IN", role=f"hours:{venue}"))
        runner.run(p("holidays-by-exchange", params={"exchange": code}, market="US" if venue == "US" else "IN", role=f"holidays:{venue}"))

    _, indexes = runner.run(p("index-list", role="reference"))
    res["indices"] = {}
    for label, needle in (("nifty50", "nifty 50"), ("indiavix", "india vix")):
        rows = [r for r in (indexes or []) if isinstance(r, dict) and needle in str(r.get("name", "")).lower()]
        exact = [r for r in rows if str(r.get("name", "")).strip().lower() == needle]
        res["indices"][label] = (exact or rows or [{}])[0].get("symbol")

    # a BSE-only company: on FMP's BSE list, ISIN not in our NSE master
    master_isins, master_symbols = all_master_isins_and_symbols()
    res["bse_only"] = None
    _, screen = runner.run(p("company-screener", params={"exchange": res["exchange_codes"]["BSE"], "limit": 50},
                             market="IN", role="bse-only:screen"))
    tried = 0
    for row in screen or []:
        if tried == 3 or not isinstance(row, dict) or not row.get("symbol"):
            break
        tried += 1
        _, prof = runner.run(p("profile", params={"symbol": row["symbol"]}, market="IN",
                               role="bse-only:profile", symbol=row["symbol"]))
        r0 = prof[0] if isinstance(prof, list) and prof else {}
        if r0.get("isin") and r0["isin"] not in master_isins and india_venue(r0) == "BSE":
            res["bse_only"] = row["symbol"]
            break

    # a lake symbol that is no longer in the NSE master
    res["delisted_india"] = None
    for sym in lake_symbols_missing_from_master(master_symbols):
        _, found = runner.run(p("search-symbol", params={"query": sym}, market="IN", role=f"delisted:{sym}"))
        hit = next((c for c in (found or []) if isinstance(c, dict) and india_venue(c)
                    and str(c.get("symbol", "")).split(".")[0].upper() == sym), None)
        if hit:
            res["delisted_india"] = {"our_symbol": sym, "fmp_symbol": hit["symbol"]}
            break

    _, found = runner.run(p("search-symbol", params={"query": INDIA_ETF_QUERY}, market="IN", role="india-etf"))
    res["india_etf"] = next((c["symbol"] for c in (found or []) if isinstance(c, dict) and india_venue(c) == "NSE"), None)
    return res


# ── steps 1-5, 7: catalog ─────────────────────────────────────────────────────
def build_catalog(res: dict[str, Any], today: date) -> list[Probe]:
    """Every probe after step 0. Symbols that did not resolve are simply absent (reported as NOT RUN)."""
    nse = {n: e["nse"] for n, e in res["india"].items() if e.get("nse")}
    in_all = [nse[n] for n in INDIA_NAMES if n in nse]
    in_sub = [nse[n] for n in INDIA_SUBSET if n in nse]
    in_qtr = [nse[n] for n in INDIA_QUARTERLY if n in nse]
    rel, infy = nse.get("RELIANCE"), nse.get("INFY")
    rel_bse = res["india"].get("RELIANCE", {}).get("bse")
    codes = res.get("exchange_codes", {"NSE": "NSE", "BSE": "BSE", "US": "NYSE"})
    full_range = {"from": HISTORY_START, "to": today.isoformat()}
    month = {"from": (today - timedelta(days=30)).isoformat(), "to": today.isoformat()}
    last_fy = today.year - 1
    out: list[Probe] = []

    def add(step: int, path: str, symbol: str | None, market: str, role: str = "", *, sym_param: str = "symbol",
            kind: str = "", core: tuple[str, ...] = (), cap: int = DEFAULT_CAP, expect_symbol: bool = True, **params: Any) -> None:
        q = dict(params)
        if symbol is not None:
            q = {sym_param: symbol, **q}
        out.append(Probe(step, path, q, market, role, symbol if expect_symbol else None, kind, core, cap))

    def both(step: int, path: str, in_syms: list[str], us_syms: list[str], **kw: Any) -> None:
        for s in in_syms:
            add(step, path, s, "IN", **kw)
        for s in us_syms:
            add(step, path, s, "US", **kw)

    # step 1 — prices
    for series in ("full", "non-split-adjusted", "dividend-adjusted"):
        both(1, f"historical-price-eod/{series}", in_all, US_NAMES, kind="eod", role="depth", **full_range)
    if rel_bse:
        add(1, "historical-price-eod/full", rel_bse, "IN", "bse-listing", kind="eod", **full_range)
        add(1, "historical-price-eod/non-split-adjusted", rel_bse, "IN", "bse-listing", kind="eod", **full_range)
    if res.get("bse_only"):
        add(1, "historical-price-eod/full", res["bse_only"], "IN", "bse-only", kind="eod", **full_range)
    if res.get("delisted_india"):
        d = res["delisted_india"]["fmp_symbol"]
        add(1, "historical-price-eod/full", d, "IN", "delisted", kind="eod", **full_range)
        add(1, "historical-price-eod/non-split-adjusted", d, "IN", "delisted", kind="eod", **full_range)
    if res.get("us_delisted"):
        add(1, "historical-price-eod/full", res["us_delisted"], "US", "delisted", kind="eod", **full_range)

    week = {"from": (today - timedelta(days=7)).isoformat(), "to": today.isoformat()}
    for interval in ("1min", "5min", "1hour"):
        both(1, f"historical-chart/{interval}", in_sub, ["AAPL", "SPY"], kind="intraday", role="recent", **week)
    for years_back in (1, 5, 10):  # intraday depth: three-day windows further back
        end = today - timedelta(days=365 * years_back)
        window = {"from": (end - timedelta(days=3)).isoformat(), "to": end.isoformat()}
        both(1, "historical-chart/1min", [rel] if rel else [], ["AAPL"], kind="intraday", role=f"depth-{years_back}y", **window)

    both(1, "quote", in_all, US_NAMES, kind="quote", core=("price",))
    if in_all:
        add(1, "batch-quote", ",".join(in_all), "IN", sym_param="symbols", kind="quote", expect_symbol=False)
    add(1, "batch-quote", ",".join(US_NAMES), "US", sym_param="symbols", kind="quote", expect_symbol=False)
    for venue in ("NSE", "BSE"):
        add(1, "batch-exchange-quote", None, "IN", f"exchange-wide:{venue}", exchange=codes[venue], short="true")
    for path in ("stock-price-change", "aftermarket-trade", "aftermarket-quote"):
        both(1, path, [rel] if rel else [], ["AAPL"])
    for label, sym in (res.get("indices") or {}).items():
        if sym:
            add(1, "historical-price-eod/full", sym, "IN", f"index:{label}", kind="eod", **full_range)
    add(1, "historical-price-eod/light", FOREX_SYMBOL, "GLOBAL", "forex", kind="eod", **full_range)
    add(1, "historical-price-eod/light", COMMODITY_SYMBOL, "GLOBAL", "commodity", kind="eod", **full_range)

    # step 2 — company and fundamentals
    both(2, "profile", in_all, US_NAMES, core=("isin", "sector", "industry", "currency"))
    if rel_bse:
        add(2, "profile", rel_bse, "IN", "bse-listing", core=("isin",))
        add(2, "income-statement", rel_bse, "IN", "bse-listing", kind="statement", period="annual", limit=200)
    for path in ("stock-peers", "market-capitalization", "shares-float", "key-executives"):
        both(2, path, in_sub, ["AAPL", "JPM"], expect_symbol=path != "stock-peers")
    both(2, "historical-market-capitalization", in_sub, ["AAPL", "JPM"], limit=5000)
    for stmt in ("income-statement", "balance-sheet-statement", "cash-flow-statement"):
        both(2, stmt, in_all, US_COMPANIES, kind="statement", core=("date", "reportedCurrency"), period="annual", limit=200)
        both(2, stmt, in_qtr, US_QUARTERLY, kind="statement", core=("date", "reportedCurrency"), period="quarter", limit=400)
        both(2, f"{stmt}-ttm", [rel] if rel else [], ["AAPL"], limit=4)
    for path in ("income-statement-as-reported", "financial-statement-full-as-reported"):
        both(2, path, [s for s in (rel, infy) if s], ["AAPL", "JPM"], period="annual", limit=50)
    for path in ("key-metrics", "ratios", "enterprise-values", "income-statement-growth", "owner-earnings"):
        both(2, path, in_sub, ["AAPL", "JPM"], limit=50)
    for path in ("key-metrics-ttm", "ratios-ttm", "financial-scores"):
        both(2, path, in_sub, ["AAPL", "JPM"])
    for path in ("revenue-product-segmentation", "revenue-geographic-segmentation", "financial-reports-dates"):
        both(2, path, [rel] if rel else [], ["AAPL"])
    both(2, "financial-reports-json", [rel] if rel else [], ["AAPL"], year=last_fy, period="FY")

    # step 3 — corporate actions and calendars
    for path in ("splits", "dividends", "earnings"):
        both(3, path, in_all, US_NAMES, role="ledger-check" if path == "splits" else "")
    for path in ("splits-calendar", "dividends-calendar", "earnings-calendar", "ipos-calendar"):
        add(3, path, None, "GLOBAL", "india-share", **month)

    # step 4 — ownership, research, alternative data
    both(4, "institutional-ownership/symbol-positions-summary", [rel] if rel else [], ["AAPL"], year=last_fy, quarter=4)
    both(4, "insider-trading/search", [rel] if rel else [], ["AAPL"], page=0, limit=100)
    for path in ("etf/holdings", "etf/info", "etf/sector-weightings"):
        both(4, path, [res["india_etf"]] if res.get("india_etf") else [], ["SPY"], expect_symbol=False)
    for path in ("news/stock", "news/press-releases"):
        both(4, path, [rel] if rel else [], ["AAPL"], sym_param="symbols", expect_symbol=False, limit=20)
    add(4, "news/general-latest", None, "GLOBAL", page=0, limit=20)
    both(4, "earning-call-transcript-dates", [s for s in (infy, rel) if s], ["AAPL"], role="transcript-dates", expect_symbol=False)
    both(4, "analyst-estimates", [s for s in (rel, infy) if s], ["AAPL"], period="annual", page=0, limit=10)
    for path in ("grades", "price-target-consensus", "ratings-snapshot"):
        both(4, path, [s for s in (rel, infy) if s], ["AAPL"])
    for path in ("esg-disclosures", "esg-ratings"):
        both(4, path, [rel] if rel else [], ["AAPL"])
    add(4, "economic-calendar", None, "GLOBAL", "india-events", **month)
    add(4, "economic-indicators", None, "US", name="GDP")
    add(4, "treasury-rates", None, "US", **month)
    add(4, "sp500-constituent", None, "US")
    add(4, "historical-sp500-constituent", None, "US")

    # step 7 — rate-limit observation (unpaced, far below the published 3,000/min)
    for _ in range(BURST_CALLS):
        out.append(Probe(7, "quote", {"symbol": "AAPL"}, "US", "burst", "AAPL", "quote", (), DEFAULT_CAP, paced=False))

    # step 5 — bulk, deliberately last so a budget stop cannot starve the rest
    add(5, "eod-bulk", None, "GLOBAL", "bulk", kind="bulk", cap=BULK_CAP, date="<last RELIANCE session>")
    add(5, "profile-bulk", None, "GLOBAL", "bulk", kind="bulk", cap=BULK_CAP, part=0)
    add(5, "income-statement-bulk", None, "GLOBAL", "bulk", kind="bulk", cap=BULK_CAP, year=last_fy, period="FY")
    return out


def run_catalog(runner: Runner, catalog: list[Probe], res: dict[str, Any], steps: set[int], today: date) -> None:
    rel = res["india"].get("RELIANCE", {}).get("nse")
    last_session: str | None = None
    for probe in catalog:
        if probe.step not in steps:
            continue
        if probe.path == "eod-bulk":
            fallback = today - timedelta(days=1)
            while fallback.weekday() >= 5:
                fallback -= timedelta(days=1)
            probe.params["date"] = last_session or fallback.isoformat()
        if probe.step == 7:
            runner.sleep(BURST_INTERVAL_S)
        record, parsed = runner.run(probe)
        if probe.path == "historical-price-eod/full" and probe.symbol == rel and rel:
            last_session = record["analysis"].get("last_date")
        if probe.role == "transcript-dates" and isinstance(parsed, list) and parsed and 4 in steps:
            rows = [r for r in parsed if isinstance(r, dict)]
            latest = max(rows, key=lambda r: str(r.get("date", "")), default=None)
            year = (latest or {}).get("fiscalYear") or (latest or {}).get("year")
            quarter = (latest or {}).get("quarter")
            if year and quarter:
                sym = probe.params["symbol"]
                runner.run(Probe(4, "earning-call-transcript", {"symbol": sym, "year": year, "quarter": quarter},
                                 probe.market, "transcript", sym, "", ("content",)))


# ── summary and leak scan ─────────────────────────────────────────────────────
def write_summary(out_dir: Path, runner: Runner, res: dict[str, Any], stop_reason: str | None,
                  planned: int, started: float) -> None:
    by_class = Counter(r["auto_class"] for r in runner.records)
    summary = {
        "created_utc": datetime.now(UTC).isoformat(timespec="seconds"),
        "stop_reason": stop_reason,
        "calls": runner.calls,
        "probes_recorded": len(runner.records),
        "probes_planned_after_step0": planned,
        "body_bytes": runner.bytes,
        "wire_bytes": runner.wire_bytes,
        "duration_s": round(time.monotonic() - started, 1),
        "limits": {"max_calls": runner.max_calls, "max_bytes": runner.max_bytes},
        "by_class": dict(by_class),
        "rate_headers_seen": sorted({k for r in runner.records for k in r["headers"]
                                     if not k.lower().startswith("content-")}),
        "resolution": res,
    }
    (out_dir / "summary.json").write_text(json.dumps(summary, indent=2, sort_keys=True, default=str))
    lines = ["# FMP probe — machine summary (provisional classes)", "",
             f"Calls {runner.calls} · body {runner.bytes / 1e6:.1f} MB · wire {runner.wire_bytes / 1e6:.1f} MB · "
             f"stop: {stop_reason or 'completed'}", "",
             "| # | step | endpoint | mkt | symbol | role | http | class | n | first | last | KB | note |",
             "|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in runner.records:
        if r["role"] == "burst":
            continue
        a = r["analysis"]
        lines.append(f"| {r['seq']} | {r['step']} | {r['path']} | {r['market']} | {r['symbol'] or ''} | {r['role']} | "
                     f"{r['status']} | {r['auto_class'][:1]} | {a.get('n')} | {a.get('first_date', '')} | "
                     f"{a.get('last_date', '')} | {r['body_bytes'] / 1024:.0f} | {r['note']} |")
    burst = [r for r in runner.records if r["role"] == "burst"]
    if burst:
        lat = [r["elapsed_s"] for r in burst]
        lines += ["", f"Burst: {len(burst)} calls, statuses {dict(Counter(r['status'] for r in burst))}, "
                      f"latency median {statistics.median(lat):.3f}s max {max(lat):.3f}s"]
    (out_dir / "summary.md").write_text("\n".join(lines) + "\n")


def scan_for_key(out_dir: Path, key: str) -> int:
    """Count output files containing the key string. Must be zero. Prints nothing about the key."""
    needle = key.encode()
    hits = 0
    for path in out_dir.rglob("*"):
        if path.is_file() and needle in path.read_bytes():
            hits += 1
    return hits


# ── commands ──────────────────────────────────────────────────────────────────
def _placeholder_resolution() -> dict[str, Any]:
    return {
        "india": {n: {"nse": f"<NSE:{n}>", "bse": "<BSE:RELIANCE>" if n == "RELIANCE" else None} for n in INDIA_NAMES},
        "indices": {"nifty50": "<NIFTY50>", "indiavix": "<INDIAVIX>"},
        "bse_only": "<BSE-only>", "delisted_india": {"fmp_symbol": "<delisted-IN>"},
        "us_delisted": "<delisted-US>", "india_etf": "<IN-ETF>",
        "exchange_codes": {"NSE": "NSE", "BSE": "BSE", "US": "NYSE"},
    }


def cmd_dry_run(steps: set[int]) -> int:
    catalog = [p for p in build_catalog(_placeholder_resolution(), date.today()) if p.step in steps]
    for probe in catalog:
        if probe.role != "burst":
            print(f"  step {probe.step} [{probe.market:6s}] {probe.label()}")
    per_step = Counter(p.step for p in catalog)
    step0_max = 2 + 2 + len(INDIA_NAMES) * 5 + 4 + 4 + 6 + 1 + 4 + 3 + 1
    transcripts = sum(1 for p in catalog if p.role == "transcript-dates")
    total = step0_max + len(catalog) + transcripts
    print(f"\nPlanned probes per step (after step 0): {dict(sorted(per_step.items()))}")
    print(f"Step 0 upper bound: {step0_max} calls · follow-on transcript calls: up to {transcripts}")
    print(f"Upper bound for the run: {total} calls (hard stop at {MAX_CALLS}); bulk runs last.")
    print("No network request was made. No key was read.")
    return 0 if total <= MAX_CALLS else 1


def cmd_probe(steps: set[int], env_path: Path) -> int:
    key = load_key(env_path)
    redact = Redactor(key)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    out_dir = OUT_ROOT / f"ingest={stamp}"
    runner = Runner(fmp_provider.make_transport(key), out_dir, redact)
    started = time.monotonic()
    today = date.today()
    res: dict[str, Any] = {}
    stop_reason = None
    planned = 0
    print(f"Writing to {out_dir.relative_to(_REPO)}")
    try:
        res = resolve(runner, key)
        (out_dir / "resolution.json").write_text(redact(json.dumps(res, indent=2, sort_keys=True, default=str)))
        catalog = build_catalog(res, today)
        planned = sum(1 for p in catalog if p.step in steps)
        run_catalog(runner, catalog, res, steps, today)
    except StopRun as exc:
        stop_reason = redact(exc)
        print(f"STOPPED: {stop_reason}")
    except KeyboardInterrupt:
        stop_reason = "interrupted by operator"
        print("STOPPED: interrupted")
    finally:
        runner.close()
        write_summary(out_dir, runner, res, stop_reason, planned, started)
    hits = scan_for_key(out_dir, key)
    print(f"\nCalls {runner.calls}/{MAX_CALLS} · body {runner.bytes / 1e6:.1f} MB of {MAX_BYTES / 1e6:.0f} MB · "
          f"auth={res.get('auth')}")
    print(f"Key-string scan of the output directory: {hits} file(s) matched (must be 0)")
    print(f"Summary: {(out_dir / 'summary.md').relative_to(_REPO)}")
    if hits:
        print("KEY LEAK DETECTED in the output directory — delete it and report before doing anything else.")
        return 3
    return 2 if stop_reason else 0


# ── cross-checks against the existing lake (plan section 6) ───────────────────
TOLERANCE = 0.001
PASS_SHARE = 0.99


def _ensure_local(files: list[Path], hydrate: bool) -> None:
    """Stop before an evicted lake file is opened; download only under --hydrate (story E17-S3)."""
    try:
        require_local(files, download=hydrate, root=_REPO, download_flag="--hydrate")
    except EvictedFilesError as exc:
        raise SystemExit(f"REFUSED: {exc}\nNothing was compared.") from None


def cmd_crosscheck(run_dir: Path, hydrate: bool) -> int:
    import pandas as pd

    sys.path.insert(0, str(_REPO))
    from qe.data.lake import LakeError, OhlcvLake
    from qe.data.session_calendar import load_calendar

    records = [json.loads(line) for line in (run_dir / "_manifest.jsonl").read_text().splitlines() if line]
    res = json.loads((run_dir / "resolution.json").read_text())
    cal = load_calendar(CALENDAR_VERSION, _REPO)
    cov_start, cov_end = cal.coverage

    def body(path: str, symbol: str | None = None, role: str | None = None) -> Any:
        for r in records:
            if r["path"] == path and r["status"] == 200 and r["body_file"] and not r["truncated"] \
                    and (symbol is None or r["symbol"] == symbol) and (role is None or r["role"] == role):
                return json.loads((run_dir / r["body_file"]).read_text())
        return None

    def fmp_close(path: str, symbol: str) -> tuple[Any, str | None]:
        rows = body(path, symbol)
        if not isinstance(rows, list) or not rows:
            return None, None
        col = "close" if "close" in rows[0] else ("adjClose" if "adjClose" in rows[0] else None)
        if not col:
            return None, None
        s = pd.Series({date.fromisoformat(str(r["date"])[:10]): float(r[col]) for r in rows if r.get(col) is not None})
        return s.sort_index(), col

    def lake_close(root: Path, market: str, symbol: str, tz: str, start: date, end: date) -> Any:
        lake = OhlcvLake(root)
        files = lake.resolve_files([symbol], start, end, market=market)
        _ensure_local(files, hydrate)
        df = lake.load_bars([symbol], start, end, market=market, files=files)
        days = df["timestamp"].dt.tz_convert(tz).dt.date
        series = pd.Series(df["close"].to_numpy(), index=days).sort_index()
        return series[~series.index.duplicated(keep="last")]

    def compare(ours: Any, theirs: Any) -> dict[str, Any]:
        joined = pd.concat([ours.rename("lake"), theirs.rename("fmp")], axis=1, join="inner").dropna()
        if joined.empty:
            return {"common_dates": 0, "pass": False}
        rel = (joined["fmp"] / joined["lake"] - 1).abs()
        share = float((rel <= TOLERANCE).mean())
        worst = rel.sort_values(ascending=False).head(5)
        return {"common_dates": len(joined), "share_within_0.1pct": round(share, 4), "pass": share >= PASS_SHARE,
                "worst": [{"date": str(d), "rel_diff": round(float(v), 5)} for d, v in worst.items()]}

    report: dict[str, Any] = {"run": run_dir.name, "tolerance": TOLERANCE, "pass_share": PASS_SHARE,
                              "nse_close": {}, "nse_dates": {}, "us_close": {}, "corporate_actions": [], "holidays": {}}

    for name in INDIA_NAMES:
        sym = res["india"].get(name, {}).get("nse")
        if not sym:
            report["nse_close"][name] = {"skipped": "not resolved on FMP"}
            continue
        try:
            ours = lake_close(NSE_LAKE_V2, "NSE", name, "Asia/Kolkata", cov_start, cov_end)
        except LakeError as exc:
            report["nse_close"][name] = {"skipped": str(exc)}
            continue
        entry: dict[str, Any] = {"fmp_symbol": sym}
        for series in ("non-split-adjusted", "full"):  # the pass rule applies to non-split-adjusted
            theirs, col = fmp_close(f"historical-price-eod/{series}", sym)
            entry[series] = {"skipped": "no FMP data"} if theirs is None else {"fmp_field": col, **compare(ours, theirs)}
        report["nse_close"][name] = entry
        theirs, _ = fmp_close("historical-price-eod/non-split-adjusted", sym)
        if theirs is not None:
            lo, hi = max(ours.index.min(), theirs.index.min(), cov_start), min(ours.index.max(), theirs.index.max(), cov_end)
            a = {d for d in ours.index if lo <= d <= hi}
            b = {d for d in theirs.index if lo <= d <= hi}
            non_sessions = sorted(d for d in b if cal.session_info(d).status == "CONFIRMED" and not cal.session_info(d).is_session)
            report["nse_dates"][name] = {
                "window": [str(lo), str(hi)], "only_lake": len(a - b), "only_fmp": len(b - a),
                "only_lake_sample": [str(d) for d in sorted(a - b)[:10]],
                "only_fmp_sample": [str(d) for d in sorted(b - a)[:10]],
                "fmp_bars_on_our_confirmed_non_sessions": [str(d) for d in non_sessions[:20]],
            }

    for sym in ("AAPL", "MSFT", "JPM", "SPY", "IBM"):
        try:
            ours = lake_close(LEGACY_LAKE, "US", sym, "America/New_York", date(2005, 1, 1), date.today())
        except LakeError as exc:
            report["us_close"][sym] = {"skipped": str(exc)}
            continue
        theirs, col = fmp_close("historical-price-eod/full", sym)
        report["us_close"][sym] = {"skipped": "no FMP data"} if theirs is None else {"fmp_field": col, **compare(ours, theirs)}

    ledger = json.loads(CA_LEDGER.read_text())["entries"]
    for ev in ledger:
        if ev["symbol"] not in INDIA_NAMES or ev["kind"] != "SPLIT_OR_BONUS":
            continue
        sym = res["india"].get(ev["symbol"], {}).get("nse")
        rows = body("splits", sym) if sym else None
        item: dict[str, Any] = {"symbol": ev["symbol"], "fmp_symbol": sym, "ledger_ex_date": ev["ex_date"],
                                "ledger_price_ratio": ev["snapped_ratio"], "match": False, "fmp_nearby": []}
        ex = date.fromisoformat(ev["ex_date"])
        for r in rows or []:
            d = _parse_day(r.get("date"))
            num, den = r.get("numerator"), r.get("denominator")
            if not d or abs((d - ex).days) > 5:
                continue
            ratio = (float(den) / float(num)) if num and den else None
            item["fmp_nearby"].append({"date": str(d), "numerator": num, "denominator": den, "price_ratio": ratio})
            if d == ex and ratio is not None and abs(ratio - ev["snapped_ratio"]) <= 0.01:
                item["match"] = True
        if rows is None:
            item["skipped"] = "no FMP splits response"
        report["corporate_actions"].append(item)

    rows = body("holidays-by-exchange", role="holidays:NSE")
    if isinstance(rows, list) and rows:
        closed = sorted({d for d in (_parse_day(r.get("date")) for r in rows if r.get("isClosed", True)) if d})
        inside = [d for d in closed if cov_start <= d <= cov_end]
        ours_closed = {e.calendar_date for e in cal.entries()
                       if e.status == "CONFIRMED" and not e.is_session and e.calendar_date.weekday() < 5}
        span = [d for d in ours_closed if inside and inside[0] <= d <= inside[-1]]
        report["holidays"] = {
            "fmp_rows": len(rows), "fmp_closed_dates_in_our_coverage": len(inside),
            "fmp_holiday_but_our_confirmed_session": [str(d) for d in inside if cal.session_info(d).is_session],
            "our_weekday_non_session_missing_in_fmp": [str(d) for d in sorted(set(span) - set(inside))][:40],
        }
    else:
        report["holidays"] = {"skipped": "no FMP NSE holiday response"}

    (run_dir / "crosscheck.json").write_text(json.dumps(report, indent=2, sort_keys=True, default=str))
    print(json.dumps(report, indent=2, sort_keys=True, default=str))
    print(f"\nWritten: {(run_dir / 'crosscheck.json')}")
    return 0


# ── offline self-test ─────────────────────────────────────────────────────────
class _FakeTransport:
    def __init__(self, key: str):
        self.key, self.auth, self.calls = key, "header", []

    def get(self, path: str, params: dict[str, Any], cap: int) -> RawResponse:
        self.calls.append((path, dict(params), self.auth))
        hdr = {"Content-Type": "application/json", "X-RateLimit-Remaining": "2999"}

        def ok(obj: Any) -> RawResponse:
            raw = json.dumps(obj).encode()
            return RawResponse(200, hdr, raw[:cap], len(raw), len(raw) > cap, 0.01)

        sym = params.get("symbol", "")
        if path == "profile" and self.auth == "header" and sym == "AAPL":
            return RawResponse(401, hdr, json.dumps({"Error Message": f"Invalid API KEY {self.key}"}).encode(), 40, False, 0.01)
        if path == "profile":
            return ok([{"symbol": sym, "isin": "X", "sector": "s", "industry": "i", "currency": "USD", "exchange": "NSE" if sym.endswith(".NS") else "NASDAQ"}])
        if path == "search-isin":
            return ok([{"symbol": "RELIANCE.NS", "exchange": "NSE"}, {"symbol": "RELIANCE.BO", "exchange": "BSE"}]
                      if params["isin"] == "INE002A01018" else [])
        if path == "income-statement":
            return ok([{"symbol": sym, "date": "2025-03-31", "filingDate": "2025-03-31", "acceptedDate": "2025-05-01 18:00:00", "reportedCurrency": "INR"},
                       {"symbol": sym, "date": "2024-03-31", "filingDate": "2024-05-02", "acceptedDate": None, "reportedCurrency": "INR"}])
        if path == "insider-trading/search":
            return ok({"Error Message": "Exclusive Endpoint : not available under your current subscription"})
        if path == "esg-ratings":
            return RawResponse(403, hdr, b"{}", 2, False, 0.01)
        if path == "eod-bulk":
            raw = ("symbol,date,close\n" + "".join(f"S{i}.NS,2026-12-18,1\n" for i in range(50))).encode()
            return RawResponse(200, {"Content-Type": "text/csv"}, raw[:cap], len(raw), len(raw) > cap, 0.01)
        if path == "treasury-rates":
            return RawResponse(429, hdr, b"", 0, False, 0.01)
        return ok([])


def cmd_self_test() -> int:
    key = "SELFTEST-KEY-0123456789"
    failures: list[str] = []

    def check(name: str, cond: bool) -> None:
        print(f"  {'PASS' if cond else 'FAIL'}  {name}")
        if not cond:
            failures.append(name)

    global EQUITY_MASTER, LEGACY_LAKE
    saved = (EQUITY_MASTER, LEGACY_LAKE)
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        EQUITY_MASTER = tmp_path / "equity_l.csv"
        EQUITY_MASTER.write_text("SYMBOL,NAME OF COMPANY, SERIES, DATE OF LISTING, PAID UP VALUE, MARKET LOT, ISIN NUMBER, FACE VALUE\n"
                                 "RELIANCE,Reliance,EQ,29-NOV-1995,10,1,INE002A01018,10\n")
        LEGACY_LAKE = tmp_path / "no-lake"
        try:
            fake = _FakeTransport(key)
            runner = Runner(fake, tmp_path / "run1", Redactor(key), sleep=lambda _s: None)
            res = resolve(runner, key)
            check("falls back to query auth when header auth is rejected", res["auth"] == "query")
            check("NSE and BSE symbols resolved from ISIN, suffixes discovered",
                  res["india"]["RELIANCE"]["nse"] == "RELIANCE.NS" and res["india"]["RELIANCE"]["bse"] == "RELIANCE.BO"
                  and res["india_suffixes"] == [".BO", ".NS"])
            check("unresolved names stay unresolved", res["india"]["INFY"]["nse"] is None)
            catalog = build_catalog(res, date(2026, 12, 21))
            check("no probe is built for an unresolved Indian symbol",
                  not any(p.market == "IN" and p.symbol and "INFY" in p.symbol for p in catalog))
            stopped = ""
            try:
                run_catalog(runner, catalog, res, {1, 2, 3, 4, 5, 7}, date(2026, 12, 21))
            except StopRun as exc:
                stopped = str(exc)
            runner.close()
            check("run stops on the first 429", "429" in stopped)
            by = {(r["path"], r["symbol"]): r for r in runner.records}
            check("empty 200 is NO DATA, never coverage", by[("splits", "RELIANCE.NS")]["auto_class"] == CLASS_NO_DATA)
            check("200 with a subscription error body is INACCESSIBLE",
                  by[("insider-trading/search", "RELIANCE.NS")]["auto_class"] == CLASS_INACCESSIBLE)
            check("HTTP 403 is INACCESSIBLE", by[("esg-ratings", "RELIANCE.NS")]["auto_class"] == CLASS_INACCESSIBLE)
            pit = by[("income-statement", "RELIANCE.NS")]["analysis"]["pit"]
            check("PIT stats flag filing date equal to period end", pit["filing_equals_period_end_rate"] == 0.5
                  and pit["accepted_present_rate"] == 0.5 and pit["accepted_has_tz_rate"] == 0.0)
            check("rate-limit headers are captured", "X-RateLimit-Remaining" in runner.records[0]["headers"])
            check("key never reaches the output directory (even when the server echoes it)",
                  scan_for_key(tmp_path / "run1", key) == 0)
            check("saved params never contain the key",
                  all("apikey" not in r["params"] for r in runner.records))

            runner2 = Runner(_FakeTransport(key), tmp_path / "run2", Redactor(key), sleep=lambda _s: None, max_calls=3)
            hit = ""
            try:
                for _ in range(5):
                    runner2.run(Probe(1, "quote", {"symbol": "AAPL"}))
            except StopRun as exc:
                hit = str(exc)
            runner2.close()
            check("call budget is a hard stop", "call budget" in hit and runner2.calls == 3)

            runner3 = Runner(_FakeTransport(key), tmp_path / "run3", Redactor(key), sleep=lambda _s: None, max_bytes=200)
            rec, _ = runner3.run(Probe(5, "eod-bulk", {"date": "2026-12-18"}, kind="bulk"))
            runner3.close()
            check("byte budget caps a response and marks it truncated",
                  rec["truncated"] and rec["body_bytes"] == 200 and rec["auto_class"] == CLASS_RESTRICTED)
            csv_resp = RawResponse(200, {}, b"symbol,date,close\nA.NS,2026-12-18,1\nB,2026-12-18,2\n", 0, False, 0.0)
            check("CSV bulk rows and Indian rows are counted",
                  analyze_body(csv_resp, Probe(5, "eod-bulk"), (".NS",))
                  == {"shape": "csv", "n": 2, "fields": ["symbol", "date", "close"], "india_rows": 1})
        finally:
            EQUITY_MASTER, LEGACY_LAKE = saved
    print("\nSELF-TEST " + ("PASSED" if not failures else f"FAILED ({len(failures)})"))
    return 1 if failures else 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("command", nargs="?", choices=("probe", "crosscheck"))
    ap.add_argument("--dry-run", action="store_true", help="print the catalog; no network, no key")
    ap.add_argument("--self-test", action="store_true", help="offline checks with a fake transport")
    ap.add_argument("--steps", default="0,1,2,3,4,5,7", help="comma-separated steps (step 0 always runs)")
    ap.add_argument("--env-file", default=str(_REPO / ".env"))
    ap.add_argument("--run", help="crosscheck: path to an ingest=<stamp> directory")
    ap.add_argument("--hydrate", action="store_true", help="crosscheck: download evicted lake files from iCloud (read-only)")
    args = ap.parse_args(argv)
    steps = {int(s) for s in args.steps.split(",") if s.strip()} | {0}

    if args.self_test:
        return cmd_self_test()
    if args.dry_run:
        return cmd_dry_run(steps)
    if args.command == "probe":
        return cmd_probe(steps, Path(args.env_file))
    if args.command == "crosscheck":
        if not args.run:
            ap.error("crosscheck needs --run <ingest directory>")
        return cmd_crosscheck(Path(args.run).resolve(), args.hydrate)
    ap.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
