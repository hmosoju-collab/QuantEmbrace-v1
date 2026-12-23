"""Refresh cadence per FMP dataset, and a refresh plan read from the landing area (story E14-S1).

The policy (``FMP_RULES``) says, for every dataset in the FMP catalog, how often it is refreshed
and how the refresh is scoped. It follows docs/fmp/10-fmp-ingestion-strategy.md section 3:

    reference lists              monthly, the whole list again
    splits and earnings          weekly, through ``splits_calendar`` / ``earnings_calendar`` windows,
                                 then per symbol for the universe symbols those windows name
    dividends                    monthly, per symbol over the universe (the dividends calendar caps
                                 at 4,000 rows per 30 days, so it cannot be the refresh)
    statements                   weekly, per symbol, for universe symbols with an earnings date
                                 since the dataset's last ingest
    daily prices                 ``eod_bulk``, one date per weekday session not yet fetched
    whole-market statements      quarterly bulk capture (doc 10 section 3.3; gives ``first_seen_at``)
    per-symbol price history,    on demand only
    single lookups

``plan_refresh`` reads the landing area — ingest directory names, ``_summary.json``,
``_manifest.jsonl`` and, for the symbol-driven rules, the landed calendar responses — and returns,
per dataset, whether a refresh is due and the exact ``fetch`` commands. It never fetches, never
reads a key, and writes nothing, except symbol files when the caller names a directory for them
(outside ``backtest-data/``). Files are checked for iCloud eviction before they are opened
(``backtesting.eviction.require_local``; ``--hydrate`` on the command downloads them).

Standard library only.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass, field
from datetime import date, timedelta
import gzip
import json
from pathlib import Path
import re
import shlex
from typing import Any

from backtesting.eviction import EvictedFilesError, require_local
from backtesting.providers.base import ProviderConfigError, ProviderError
from backtesting.providers.ingest import LOCK_NAME, MANIFEST_NAME, SUMMARY_NAME
from backtesting.providers.validate import parse_records

CADENCES = ("daily", "weekly", "monthly", "quarterly", "on_demand")
METHODS = (
    "full",              # the whole list again; the dataset takes no scope
    "fixed_scope",       # the same fixed scope values every time
    "calendar_window",   # a calendar dataset, for the dates since the last window fetched
    "calendar_symbols",  # per symbol, for universe symbols with a calendar event since the last ingest
    "universe_symbols",  # per symbol, over the whole universe file
    "session_dates",     # one date per weekday session not yet fetched (eod_bulk)
    "bulk_periods",      # whole-market statement bulk for the two most recently ended quarters
    "none",              # on demand only; no cadence
)
STATUSES = ("DUE", "NOT_DUE", "NO_BASELINE", "INCOMPLETE", "RUNNING", "WAITING", "NEEDS_UNIVERSE",
            "ON_DEMAND", "NO_RULE", "ERROR")

CALENDAR_WINDOW_DAYS = 14  # one calendar request covers at most this many days (earnings: ~3,800 rows / 30 days)
MIN_LOOKBACK_DAYS = 7      # a weekly refresh always looks back at least a week
INLINE_SYMBOLS_MAX = 25    # longer symbol lists need a symbols file (``symbols_out``)
SCRIPT = "scripts/backtest/fmp_ingest.py"
_INGEST_RE = re.compile(r"^ingest_date=(\d{4}-\d{2}-\d{2})$")
_INDIAN = (".NS", ".BO")
EXCHANGES = ("NSE", "BSE", "NYSE", "NASDAQ", "AMEX")  # the five fetched in Wave 1 (doc 10 section 3.1)

# Default universe files (one symbol per line, '#' comments allowed). Keys are used by the rules.
UNIVERSE_FILES = {
    "us": "docs/fmp/evidence/universes/us_universe.txt",
    "in": "docs/fmp/evidence/universes/in_universe.txt",
    "in_statements": "docs/fmp/evidence/universes/in_top500.txt",
}


@dataclass(frozen=True)
class RefreshRule:
    dataset: str
    cadence: str
    method: str
    note: str
    sets: tuple[tuple[str, tuple[str, ...]], ...] = ()  # fixed scope values, e.g. (("period", ("annual",)),)
    universe: str | None = None  # key into the universe files
    source: str | None = None    # the calendar dataset whose rows choose the symbols
    market: str | None = None    # "US" or "IN": which symbols of the source qualify


def _rule(dataset: str, cadence: str, method: str, note: str, **kw: Any) -> RefreshRule:
    return RefreshRule(dataset, cadence, method, note, **kw)


_REF = "reference list; doc 10 section 3.1: refresh monthly"
_ANNUAL_QUARTER = (("period", ("annual", "quarter")),)
_STATEMENTS_US = "doc 10 section 3.3: weekly, for symbols with an earnings date since the last ingest"
_STATEMENTS_IN = ("India twin, RESEARCH_ONLY (no publication dates); same weekly rule over the liquid "
                  "subset (doc 10 section 3.3); the whole-market forward capture is income_statement_bulk")

FMP_RULES: dict[str, RefreshRule] = {r.dataset: r for r in (
    # ── reference (Wave 1) ──
    _rule("stock_list", "monthly", "full", _REF),
    _rule("statement_symbol_list", "monthly", "full", _REF),
    _rule("profile_bulk", "monthly", "full", _REF),
    _rule("available_exchanges", "monthly", "full", _REF),
    _rule("index_list", "monthly", "full", _REF),
    _rule("delisted_companies", "monthly", "full", _REF + " (about 175 pages)"),
    _rule("symbol_changes", "monthly", "full", _REF),
    _rule("sp500_constituent", "monthly", "full", _REF),
    _rule("sp500_constituent_history", "monthly", "full", _REF),
    _rule("exchange_market_hours", "monthly", "fixed_scope", _REF, sets=(("exchange", EXCHANGES),)),
    _rule("holidays_by_exchange", "monthly", "fixed_scope",
          "reference; each response covers about one year ahead, so a monthly pull keeps it current",
          sets=(("exchange", EXCHANGES),)),
    _rule("search_isin", "on_demand", "none", "single lookups; profile_bulk carries ISINs for the whole list"),
    _rule("profile", "on_demand", "none", "single lookups; profile_bulk is the monthly refresh"),
    # ── prices ──
    _rule("eod_bulk", "daily", "session_dates",
          "doc 10 section 3.4: daily increment, one call per session (1.6 MB); weekends are skipped, "
          "exchange holidays are not known offline and come back with few or no rows"),
    _rule("eod_full", "on_demand", "none",
          "history backfill (Wave 4); the daily increment is eod_bulk. A split rewrites adjusted "
          "history: per-symbol re-pulls are decided in the US price root's story (E10-S1/E10-S2)"),
    _rule("eod_non_split_adjusted", "on_demand", "none", "history backfill; see eod_full"),
    _rule("eod_dividend_adjusted", "on_demand", "none", "history backfill; see eod_full"),
    # ── fundamentals ──
    _rule("income_statement", "weekly", "calendar_symbols", _STATEMENTS_US, sets=_ANNUAL_QUARTER,
          universe="us", source="earnings_calendar", market="US"),
    _rule("balance_sheet_statement", "weekly", "calendar_symbols", _STATEMENTS_US, sets=_ANNUAL_QUARTER,
          universe="us", source="earnings_calendar", market="US"),
    _rule("cash_flow_statement", "weekly", "calendar_symbols", _STATEMENTS_US, sets=_ANNUAL_QUARTER,
          universe="us", source="earnings_calendar", market="US"),
    _rule("financial_statement_full_as_reported", "weekly", "calendar_symbols",
          _STATEMENTS_US + "; annual only (quarterly was not probed)", sets=(("period", ("annual",)),),
          universe="us", source="earnings_calendar", market="US"),
    _rule("income_statement_in", "weekly", "calendar_symbols", _STATEMENTS_IN, sets=_ANNUAL_QUARTER,
          universe="in_statements", source="earnings_calendar", market="IN"),
    _rule("balance_sheet_statement_in", "weekly", "calendar_symbols", _STATEMENTS_IN, sets=_ANNUAL_QUARTER,
          universe="in_statements", source="earnings_calendar", market="IN"),
    _rule("cash_flow_statement_in", "weekly", "calendar_symbols", _STATEMENTS_IN, sets=_ANNUAL_QUARTER,
          universe="in_statements", source="earnings_calendar", market="IN"),
    _rule("income_statement_bulk", "quarterly", "bulk_periods",
          "doc 10 section 3.3: whole-market forward capture each quarter, latest two periods; gives each "
          "new period a first_seen_at from our own clock. FMP's year/period labels for non-calendar "
          "fiscal years (India: April-March) are UNVERIFIED: run the first capture as a --trial"),
    # ── corporate actions and calendars ──
    _rule("splits_calendar", "weekly", "calendar_window", "doc 10 section 3.2: weekly calendar window"),
    _rule("earnings_calendar", "weekly", "calendar_window",
          "doc 10 section 3.2: weekly calendar window; also chooses the statement refreshes"),
    _rule("dividends_calendar", "on_demand", "none",
          "not a refresh source: 4,000-row cap per 30-day window (doc 05); dividends refresh per symbol"),
    _rule("splits", "weekly", "calendar_symbols",
          "doc 10 section 3.2: per symbol, for universe symbols in the splits calendar since the last ingest",
          universe="us", source="splits_calendar", market="US"),
    _rule("splits_in", "weekly", "calendar_symbols",
          "India twin of splits; same rule over the Indian universe", universe="in", source="splits_calendar",
          market="IN"),
    _rule("earnings", "weekly", "calendar_symbols",
          "doc 10 section 3.2: per symbol, for universe symbols in the earnings calendar since the last ingest",
          universe="us", source="earnings_calendar", market="US"),
    _rule("dividends", "monthly", "universe_symbols",
          "doc 10 section 3.2: per symbol monthly (the dividends calendar caps at 4,000 rows)", universe="us"),
    _rule("dividends_in", "monthly", "universe_symbols", "India twin of dividends; same rule", universe="in"),
)}


# ── result types ──────────────────────────────────────────────────────────────
@dataclass
class RefreshCommand:
    dataset: str
    sets: dict[str, list[str]]
    text: str
    purpose: str
    est_calls: int = 0
    est_decoded_bytes: int = 0
    symbols: int = 0
    symbols_file: str | None = None


@dataclass
class RefreshItem:
    dataset: str
    cadence: str
    method: str
    status: str
    last_ingest: str | None
    detail: str
    note: str = ""
    commands: list[RefreshCommand] = field(default_factory=list)


@dataclass
class RefreshPlan:
    as_of: str
    landing_root: str
    running_job: str | None
    items: list[RefreshItem]

    @property
    def due_commands(self) -> list[RefreshCommand]:
        return [c for i in self.items if i.status == "DUE" for c in i.commands]

    def to_json(self) -> dict[str, Any]:
        out = asdict(self)
        cmds = self.due_commands
        out["totals"] = {"commands": len(cmds), "est_calls": sum(c.est_calls for c in cmds),
                         "est_decoded_bytes": sum(c.est_decoded_bytes for c in cmds)}
        return out


# ── dates ─────────────────────────────────────────────────────────────────────
def quarter_of(d: date) -> tuple[int, int]:
    return d.year, (d.month - 1) // 3 + 1


def previous_quarters(as_of: date, n: int = 2) -> list[tuple[int, int]]:
    """The ``n`` most recently ended calendar quarters before ``as_of``, oldest first."""
    year, q = quarter_of(as_of)
    out = []
    for _ in range(n):
        q -= 1
        if q == 0:
            year, q = year - 1, 4
        out.append((year, q))
    return out[::-1]


def weekdays(start: date, end: date) -> list[date]:
    days, d = [], start
    while d <= end:
        if d.weekday() < 5:
            days.append(d)
        d += timedelta(days=1)
    return days


def split_windows(start: date, end: date, size: int = CALENDAR_WINDOW_DAYS) -> list[tuple[date, date]]:
    out, lo = [], start
    while lo <= end:
        hi = min(end, lo + timedelta(days=size - 1))
        out.append((lo, hi))
        lo = hi + timedelta(days=1)
    return out


def _parse_date(value: Any) -> date | None:
    try:
        return date.fromisoformat(str(value)[:10])
    except (TypeError, ValueError):
        return None


def _is_due(cadence: str, latest: date, as_of: date) -> tuple[bool, str]:
    if cadence == "monthly":
        due = (latest.year, latest.month) < (as_of.year, as_of.month)
        nxt = date(latest.year + (latest.month == 12), latest.month % 12 + 1, 1)
        return due, f"next due {nxt.isoformat()[:7]} (once per calendar month)"
    if cadence == "quarterly":
        due = quarter_of(latest) < quarter_of(as_of)
        y, q = quarter_of(latest)
        y, q = (y + 1, 1) if q == 4 else (y, q + 1)
        return due, f"next due {y}-Q{q} (once per calendar quarter)"
    if cadence == "weekly":
        age = (as_of - latest).days
        return age >= 7, f"last ingest {age} day(s) ago; due at 7"
    raise ProviderConfigError(f"cadence {cadence!r} has no due rule")


# ── the landing area ──────────────────────────────────────────────────────────
class Landing:
    """Read-only view of one provider's landing area. Nothing is opened before ``require_local``."""

    def __init__(self, root: Path):
        self.root = Path(root)

    def ingest_dates(self, dataset: str) -> list[date]:
        base = self.root / f"dataset={dataset}"
        if not base.is_dir():
            return []
        found = [_INGEST_RE.match(p.name) for p in base.iterdir() if p.is_dir()]
        return sorted(date.fromisoformat(m.group(1)) for m in found if m)

    def ingest_dir(self, dataset: str, d: date) -> Path:
        return self.root / f"dataset={dataset}" / f"ingest_date={d.isoformat()}"

    def running_job(self) -> str | None:
        lock = self.root / LOCK_NAME
        if not lock.exists():
            return None
        try:
            return str(json.loads(lock.read_text(encoding="utf-8")).get("job_id") or "unknown")
        except (OSError, ValueError):
            return "unknown"

    def summary(self, dataset: str, d: date) -> dict[str, Any] | None:
        path = self.ingest_dir(dataset, d) / SUMMARY_NAME
        if not path.is_file():
            return None
        require_local([path], root=self.root, download_flag="--hydrate")
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {"_unreadable": True}

    def accepted(self, dataset: str) -> list[tuple[date, dict[str, Any]]]:
        """Manifest lines of responses kept on disk, across every ingest of ``dataset``."""
        dates = self.ingest_dates(dataset)
        manifests = [self.ingest_dir(dataset, d) / MANIFEST_NAME for d in dates]
        require_local([m for m in manifests if m.is_file()], root=self.root, download_flag="--hydrate")
        out = []
        for d, manifest in zip(dates, manifests, strict=True):
            if not manifest.is_file():
                continue
            for line in manifest.read_text(encoding="utf-8").splitlines():
                try:
                    record = json.loads(line)
                except ValueError:
                    continue
                if record.get("body_file") and not record.get("problem") and isinstance(record.get("params"), dict):
                    out.append((d, record))
        return out

    def rows(self, dataset: str, records: Sequence[tuple[date, dict[str, Any]]],
             content_type: str = "json") -> list[dict[str, Any]]:
        paths = [self.ingest_dir(dataset, d) / str(r["body_file"]) for d, r in records]
        paths = [p for p in paths if p.is_file()]
        require_local(paths, root=self.root, download_flag="--hydrate")
        rows: list[dict[str, Any]] = []
        for path in paths:
            try:
                rows.extend(parse_records(gzip.decompress(path.read_bytes()), content_type))
            except (OSError, EOFError, ValueError) as exc:
                raise ProviderError(f"cannot read the landed response {path.name} of {dataset!r} "
                                    f"({type(exc).__name__}); run validate on that ingest") from exc
        return rows


def read_symbols(path: Path) -> list[str]:
    lines = Path(path).read_text(encoding="utf-8").splitlines()
    return [ln.strip() for ln in lines if ln.strip() and not ln.lstrip().startswith("#")]


def _is_indian(symbol: str) -> bool:
    return symbol.upper().endswith(_INDIAN)


def _covered_days(records: Iterable[tuple[date, dict[str, Any]]]) -> set[date]:
    days: set[date] = set()
    for _, record in records:
        lo, hi = _parse_date(record["params"].get("from")), _parse_date(record["params"].get("to"))
        if lo and hi and lo <= hi:
            d = lo
            while d <= hi:
                days.add(d)
                d += timedelta(days=1)
    return days


# ── the planner ───────────────────────────────────────────────────────────────
class _Planner:
    def __init__(self, adapter: Any, *, as_of: date, repo_root: Path, universe_files: Mapping[str, Path],
                 symbols_out: Path | None, forbidden_out: Sequence[Path]):
        self.adapter = adapter
        self.landing = Landing(adapter.landing_root)
        self.as_of = as_of
        self.repo_root = Path(repo_root)
        self.universe_files = {k: Path(v) for k, v in universe_files.items()}
        self.symbols_out = Path(symbols_out) if symbols_out else None
        self.forbidden_out = [Path(p) for p in forbidden_out]
        self._universes: dict[str, list[str] | None] = {}
        self.running = self.landing.running_job()

    # -- helpers ---------------------------------------------------------------------
    def _display(self, path: Path) -> str:
        try:
            return str(Path(path).resolve().relative_to(self.repo_root.resolve()))
        except ValueError:
            return str(path)

    def universe(self, key: str) -> list[str] | None:
        if key not in self._universes:
            path = self.universe_files.get(key)
            self._universes[key] = read_symbols(path) if path is not None and path.is_file() else None
        return self._universes[key]

    def command(self, dataset: str, sets: Mapping[str, Sequence[str]], purpose: str, *,
                symbols_file: Path | None = None) -> RefreshCommand:
        sets = {k: [str(v) for v in vs] for k, vs in sets.items()}
        estimate_sets = dict(sets)
        argv = ["python3", SCRIPT, "fetch", "--dataset", dataset]
        symbols = 0
        if symbols_file is not None:
            listed = read_symbols(symbols_file)
            estimate_sets["symbol"] = listed
            symbols = len(listed)
            argv += ["--symbols-file", self._display(symbols_file)]
        elif "symbol" in sets:
            symbols = len(sets["symbol"])
            argv += ["--symbols", ",".join(sets["symbol"])]
        for key, values in sets.items():
            if key != "symbol":
                argv += ["--set", f"{key}={','.join(values)}"]
        plan = self.adapter.plan(dataset, {"sets": estimate_sets})  # no network; refuses a market mismatch
        return RefreshCommand(dataset, sets, " ".join(shlex.quote(a) for a in argv), purpose,
                              plan.est_calls, plan.est_decoded_bytes, symbols,
                              self._display(symbols_file) if symbols_file is not None else None)

    def symbol_command(self, dataset: str, symbols: list[str], extra: Mapping[str, Sequence[str]],
                       purpose: str) -> RefreshCommand | str:
        """Inline symbols when the list is short; a symbols file in ``symbols_out`` otherwise."""
        if len(symbols) <= INLINE_SYMBOLS_MAX:
            return self.command(dataset, {"symbol": symbols, **extra}, purpose)
        if self.symbols_out is None:
            return (f"{len(symbols)} symbols are due, too many to show inline; rerun with --symbols-out DIR "
                    "to write them to a file the fetch command can use")
        path = self.symbols_out / f"{dataset}-{self.as_of.isoformat()}.txt"
        header = (f"# refresh-plan {self.as_of.isoformat()}: {dataset} ({purpose})\n"
                  "# written by fmp_ingest.py refresh-plan; one symbol per line\n")
        path.write_text(header + "\n".join(symbols) + "\n", encoding="utf-8")
        return self.command(dataset, dict(extra), purpose, symbols_file=path)

    # -- per method ------------------------------------------------------------------
    def item(self, dataset: str) -> RefreshItem:
        rule = FMP_RULES.get(dataset)
        dates = self.landing.ingest_dates(dataset)
        last = dates[-1] if dates else None
        last_s = last.isoformat() if last else None
        if rule is None:
            return RefreshItem(dataset, "-", "-", "NO_RULE", last_s,
                               "no refresh rule declared for this dataset (services/backtesting/providers/refresh.py)")
        item = RefreshItem(dataset, rule.cadence, rule.method, "NOT_DUE", last_s, "", rule.note)
        if rule.method == "none":
            item.status, item.detail = "ON_DEMAND", "no cadence; fetched only when a study asks for it"
            return item
        if last is None and rule.method == "calendar_window":
            self._calendar_window(rule, item, None)  # a calendar has no backfill: its first window is a refresh
            return item
        if last is None:
            item.status = "NO_BASELINE"
            item.detail = "nothing landed yet; the first fetch is a doc 10 wave with its own approved plan"
            return item
        if self.running and self.running == f"{dataset}@{last_s}":
            item.status, item.detail = "RUNNING", f"a fetch of this ingest is running now (lock: {self.running})"
            return item
        summary = self.landing.summary(dataset, last)
        if summary is None or summary.get("_unreadable") or not _summary_ok(summary):
            item.status = "INCOMPLETE"
            why = ("no readable _summary.json" if summary is None or summary.get("_unreadable")
                   else _summary_problem(summary))
            item.detail = (f"the latest ingest ({last_s}) did not finish: {why}. Resume it with its original "
                           f"command plus --ingest-date {last_s} before refreshing")
            spec = self.adapter.spec(dataset)
            if not spec.scope:
                item.commands.append(RefreshCommand(
                    dataset, {}, f"python3 {SCRIPT} fetch --dataset {dataset} --ingest-date {last_s}",
                    "resume the unfinished ingest"))
            return item
        try:
            getattr(self, f"_{rule.method}")(rule, item, last)
        except EvictedFilesError:
            raise  # the whole command stops with the list (``--hydrate`` downloads them)
        except ProviderError as exc:  # e.g. a universe file with symbols of the wrong market
            item.status, item.detail, item.commands = "ERROR", str(exc), []
        return item

    def _cadence(self, rule: RefreshRule, item: RefreshItem, last: date) -> bool:
        due, why = _is_due(rule.cadence, last, self.as_of)
        if not due:
            item.status, item.detail = "NOT_DUE", why
        return due

    def _full(self, rule: RefreshRule, item: RefreshItem, last: date) -> None:
        if self._cadence(rule, item, last):
            item.status, item.detail = "DUE", "the whole list again"
            item.commands.append(self.command(rule.dataset, {}, "the whole list"))

    def _fixed_scope(self, rule: RefreshRule, item: RefreshItem, last: date) -> None:
        if self._cadence(rule, item, last):
            item.status, item.detail = "DUE", "the same scope as before"
            item.commands.append(self.command(rule.dataset, dict(rule.sets), "fixed scope"))

    def _universe_symbols(self, rule: RefreshRule, item: RefreshItem, last: date) -> None:
        if not self._cadence(rule, item, last):
            return
        path = self.universe_files.get(rule.universe or "")
        if self.universe(rule.universe or "") is None:
            item.status, item.detail = "NEEDS_UNIVERSE", f"universe file not found: {path}"
            return
        item.status, item.detail = "DUE", f"every symbol of the {rule.universe} universe"
        item.commands.append(self.command(rule.dataset, dict(rule.sets), f"{rule.universe} universe",
                                          symbols_file=path))

    def _calendar_window(self, rule: RefreshRule, item: RefreshItem, last: date | None) -> None:
        if last is not None and not self._cadence(rule, item, last):
            return
        covered = _covered_days(self.landing.accepted(rule.dataset)) if last is not None else set()
        last_to = max(covered) if covered else None
        floor = self.as_of - timedelta(days=MIN_LOOKBACK_DAYS)
        start = min(last_to + timedelta(days=1), floor) if last_to else floor
        windows = split_windows(start, self.as_of)
        item.status = "DUE"
        item.detail = (f"window {start} .. {self.as_of} in {len(windows)} request(s) of at most "
                       f"{CALENDAR_WINDOW_DAYS} days; last covered day {last_to or '- (first window)'}")
        for lo, hi in windows:
            item.commands.append(self.command(rule.dataset, {"from": [lo.isoformat()], "to": [hi.isoformat()]},
                                              f"window {lo} .. {hi}"))

    def _calendar_symbols(self, rule: RefreshRule, item: RefreshItem, last: date) -> None:
        if not self._cadence(rule, item, last):
            return
        universe = self.universe(rule.universe or "")
        if universe is None:
            item.status = "NEEDS_UNIVERSE"
            item.detail = f"universe file not found: {self.universe_files.get(rule.universe or '')}"
            return
        assert rule.source is not None
        lo = min(last, self.as_of - timedelta(days=MIN_LOOKBACK_DAYS))
        hi = self.as_of - timedelta(days=1)
        records = self.landing.accepted(rule.source)
        covered = _covered_days(records)
        gap = [d for d in _days(lo, hi) if d not in covered]
        if gap:
            item.status = "WAITING"
            item.detail = (f"{rule.source} does not cover {gap[0]} .. {gap[-1]} yet: fetch its refresh first "
                           "(listed above when due), then run refresh-plan again")
            return
        wanted = set(universe)
        relevant = [(d, r) for d, r in records if _overlaps(r["params"], lo, hi)]
        rows = self.landing.rows(rule.source, relevant, self.adapter.spec(rule.source).content_type)
        symbols = sorted({
            str(row.get("symbol")) for row in rows
            if (day := _parse_date(row.get("date"))) and lo <= day <= hi
            and str(row.get("symbol")) in wanted and _is_indian(str(row.get("symbol"))) == (rule.market == "IN")
        })
        if not symbols:
            item.status = "NOT_DUE"
            item.detail = f"no {rule.universe} universe symbol has a {rule.source} date in {lo} .. {hi}"
            return
        purpose = f"{len(symbols)} symbol(s) with a {rule.source} date in {lo} .. {hi}"
        made = self.symbol_command(rule.dataset, symbols, dict(rule.sets), purpose)
        item.status = "DUE"
        if isinstance(made, str):
            item.detail = made
        else:
            item.detail = purpose
            item.commands.append(made)

    def _session_dates(self, rule: RefreshRule, item: RefreshItem, last: date) -> None:
        fetched = {d for _, r in self.landing.accepted(rule.dataset) if (d := _parse_date(r["params"].get("date")))}
        newest = max(fetched) if fetched else None
        if newest is None:
            item.status, item.detail = "NO_BASELINE", "no session date has landed yet"
            return
        missing = weekdays(newest + timedelta(days=1), self.as_of - timedelta(days=1))
        if not missing:
            item.status, item.detail = "NOT_DUE", f"every weekday through {newest} has landed"
            return
        item.status = "DUE"
        item.detail = f"{len(missing)} weekday session(s) after {newest}"
        if len(missing) > 20:
            item.detail += "; a long gap: check the plan's size before fetching"
        item.commands.append(self.command(rule.dataset, {"date": [d.isoformat() for d in missing]},
                                          f"{len(missing)} session date(s)"))

    def _bulk_periods(self, rule: RefreshRule, item: RefreshItem, last: date) -> None:
        if not self._cadence(rule, item, last):
            return
        quarters = previous_quarters(self.as_of, 2)
        by_year: dict[int, list[str]] = {}
        for year, q in quarters:
            by_year.setdefault(year, []).append(f"Q{q}")
        item.status = "DUE"
        item.detail = "the two most recently ended calendar quarters: " + ", ".join(f"{y}-Q{q}" for y, q in quarters)
        for year, periods in sorted(by_year.items()):
            item.commands.append(self.command(rule.dataset, {"year": [str(year)], "period": periods},
                                              f"year {year}, {','.join(periods)}"))


def _days(lo: date, hi: date) -> list[date]:
    out, d = [], lo
    while d <= hi:
        out.append(d)
        d += timedelta(days=1)
    return out


def _overlaps(params: Mapping[str, Any], lo: date, hi: date) -> bool:
    a, b = _parse_date(params.get("from")), _parse_date(params.get("to"))
    return bool(a and b and a <= hi and b >= lo)


def _summary_ok(summary: Mapping[str, Any]) -> bool:
    return (summary.get("stop_reason") is None and not summary.get("scopes_incomplete")
            and not summary.get("scopes_not_run"))


def _summary_problem(summary: Mapping[str, Any]) -> str:
    if summary.get("stop_reason"):
        return f"stopped ({summary['stop_reason']})"
    parts = []
    if summary.get("scopes_incomplete"):
        parts.append(f"{len(summary['scopes_incomplete'])} scope item(s) incomplete")
    if summary.get("scopes_not_run"):
        parts.append(f"{summary['scopes_not_run']} scope item(s) not run")
    return ", ".join(parts) or "not finished"


def _inside(path: Path, roots: Sequence[Path]) -> bool:
    resolved = Path(path).resolve()
    return any(resolved == r.resolve() or resolved.is_relative_to(r.resolve()) for r in roots)


def plan_refresh(adapter: Any, *, as_of: date, repo_root: Path, datasets: Sequence[str] | None = None,
                 universe_files: Mapping[str, Path] | None = None, symbols_out: Path | None = None,
                 forbidden_out: Sequence[Path] = ()) -> RefreshPlan:
    """Which datasets are due on ``as_of`` and the exact fetch commands. No network, no key.

    ``adapter`` is an ``FmpAdapter`` (only ``landing_root``, ``spec``, ``catalog`` and ``plan`` are
    used). ``symbols_out`` is the one place anything is written (symbol files); it must exist and
    lie outside every directory in ``forbidden_out``.
    """
    catalog = adapter.catalog()
    names = list(datasets) if datasets else sorted(catalog)
    for name in names:
        adapter.spec(name)  # unknown dataset -> CatalogError
    if symbols_out is not None:
        symbols_out = Path(symbols_out)
        if not symbols_out.is_dir():
            raise ProviderConfigError(f"--symbols-out {symbols_out} is not an existing directory")
        if _inside(symbols_out, forbidden_out):
            raise ProviderConfigError(f"--symbols-out {symbols_out} is inside backtest-data/; "
                                      "choose a directory outside the data folder")
    if universe_files is None:
        universe_files = {k: Path(repo_root) / v for k, v in UNIVERSE_FILES.items()}
    planner = _Planner(adapter, as_of=as_of, repo_root=repo_root, universe_files=universe_files,
                       symbols_out=symbols_out, forbidden_out=forbidden_out)
    items = [planner.item(name) for name in names]
    return RefreshPlan(as_of.isoformat(), str(adapter.landing_root), planner.running, items)
