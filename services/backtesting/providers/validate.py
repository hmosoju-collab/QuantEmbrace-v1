"""Validate a landed ingest and write its gate report (story E09-S5).

``validate_ingest`` reads one ingest directory (see ``ingest.py``) and answers one
question: is what landed intact, complete and shaped as the catalog says? It makes no
network call and reads no credential. It never changes, moves or deletes a raw file.

What is checked:

    integrity     every response file named in the manifest exists and matches its
                  SHA-256; no stray file; every request hash matches its parameters
    completeness  the paging rules are replayed over the files on disk, so a response at
                  a row cap, a missing page or a failed request shows up as INCOMPLETE —
                  independently of what the fetch run reported about itself
    last run      the latest fetch run finished (no stop, no scope item left unrun)
    schema        required fields are present in every row; declared field types parse;
                  fields the catalog does not declare are recorded and never fatal
    content       the symbol returned is the symbol asked for; no duplicate dates in a
                  date-windowed series; plus any dataset checks the provider adds

Verdict: PASS when no finding is an ERROR, else FAIL. A PASS is not a promotion — the
data stays LOW trust until a human approves the dataset in the registry (``registry.py``).

Two files are written next to the ingest: ``_gate_report.json`` and ``_gate_report.md``.
Both are deterministic (no wall-clock time), so validating an unchanged ingest again
reproduces the same bytes. The registry pins the JSON's SHA-256: an approval is for one
report, and a different report needs a new approval.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator, Mapping, Sequence
import csv
from dataclasses import asdict, dataclass
from datetime import UTC, date, datetime
import gzip
import hashlib
import io
import json
import math
from pathlib import Path
from typing import Any, Protocol
import zlib

from backtesting.eviction import require_local
from backtesting.providers.base import FetchRequest, ProviderError
from backtesting.providers.catalog import DatasetSpec
from backtesting.providers.ingest import MANIFEST_NAME, RESPONSES_DIR, SUMMARY_NAME, _atomic_write
from backtesting.providers.paging import fetch_paged
from backtesting.providers.transport import RawResponse

REPORT_JSON = "_gate_report.json"
REPORT_MD = "_gate_report.md"
REPORT_VERSION = 1
ERROR, WARN, INFO = "ERROR", "WARN", "INFO"
PASS, FAIL = "PASS", "FAIL"
_MAX_EXAMPLES = 5


class IngestCorrupt(ProviderError):
    """A response file is missing, unreadable or does not match its manifest hash."""


@dataclass(frozen=True)
class Finding:
    check: str
    severity: str  # ERROR fails the gate; WARN and INFO do not
    message: str
    count: int = 0
    examples: tuple[str, ...] = ()


@dataclass(frozen=True)
class Entry:
    """One accepted response on disk, as the manifest describes it."""

    request_hash: str
    params: Mapping[str, Any]
    retrieved_at: str  # manifest ``ts_utc`` of the line that recorded the file
    sha256: str
    path: Path
    scope_id: str


@dataclass(frozen=True)
class LandedResponse:
    """A verified response with its rows parsed. ``raw_ref`` is what curated rows cite."""

    request_hash: str
    params: Mapping[str, Any]
    retrieved_at: datetime
    raw_ref: str
    records: tuple[Mapping[str, Any], ...]
    scope_id: str = ""


class Check(Protocol):
    """A streaming check: sees every response once, then reports."""

    name: str

    def feed(self, resp: LandedResponse) -> None: ...

    def finish(self) -> list[Finding]: ...


CheckFactory = Callable[[DatasetSpec], Check]


# ── reading an ingest ─────────────────────────────────────────────────────────
def parse_records(body: bytes, content_type: str) -> list[dict[str, Any]]:
    """Rows of one response. Raises ``ValueError`` on a shape the checks cannot read."""
    text = body.decode("utf-8", errors="replace")
    if content_type == "csv":
        reader = csv.reader(io.StringIO(text))
        header = [c.strip().strip('"') for c in next(reader, [])]
        rows = []
        for raw in reader:
            if not raw:
                continue
            if len(raw) != len(header):
                raise ValueError(f"CSV row has {len(raw)} cells, header has {len(header)}")
            rows.append(dict(zip(header, raw, strict=True)))
        return rows
    if not text.strip():
        return []
    data = json.loads(text)
    if isinstance(data, dict):
        data = [data]
    if not isinstance(data, list) or any(not isinstance(r, dict) for r in data):
        raise ValueError("JSON body is not a list of objects")
    return data


def _scope_id(spec: DatasetSpec, params: Mapping[str, Any]) -> str:
    return json.dumps({k: params.get(k) for k in spec.scope}, sort_keys=True, default=str)


class IngestView:
    """The manifest and response files of one ingest directory, read-only.

    Constructing it reads the manifest only. Structural problems (a file the manifest
    names is missing, a stray file, a request hash that does not match its parameters)
    are collected in ``findings``; a response body is read and hash-checked by ``read``.
    """

    def __init__(self, spec: DatasetSpec, ingest_dir: Path, *, ingest_ref: str):
        self.spec = spec
        self.ingest_dir = Path(ingest_dir)
        self.ingest_ref = ingest_ref.rstrip("/")
        self.findings: list[Finding] = []
        self.records: list[dict[str, Any]] = []  # every parseable manifest line
        self.entries: list[Entry] = []
        self.torn_lines = 0
        manifest = self.ingest_dir / MANIFEST_NAME
        if not manifest.is_file():
            self.findings.append(Finding("manifest", ERROR, f"no {MANIFEST_NAME} in {self.ingest_ref}"))
            return
        # Stop with a list instead of hanging if iCloud evicted anything this ingest needs.
        require_local([manifest, self.ingest_dir / SUMMARY_NAME], root=self.ingest_dir, download_flag="--hydrate")
        with open(manifest, encoding="utf-8") as fh:
            for line in fh:
                if not line.strip():
                    continue
                try:
                    record = json.loads(line)
                except ValueError:
                    self.torn_lines += 1
                    continue
                if isinstance(record, dict):
                    self.records.append(record)
                else:
                    self.torn_lines += 1
        if self.torn_lines:
            self.findings.append(Finding(
                "manifest", WARN, "unparseable manifest line(s), left by an interrupted run; "
                "the response files and their hashes are what is checked", self.torn_lines))
        if not self.records:
            self.findings.append(Finding("manifest", ERROR, "the manifest has no readable line"))
            return
        self._index()

    def _index(self) -> None:
        spec = self.spec
        latest: dict[str, dict[str, Any]] = {}
        bad_hash: list[str] = []
        wrong_dataset = 0
        for record in self.records:
            if record.get("dataset") != spec.name:
                wrong_dataset += 1
                continue
            request_hash = str(record.get("request_hash", ""))
            params = record.get("params") if isinstance(record.get("params"), dict) else {}
            expected = FetchRequest(spec.name, str(record.get("path", "")), params).request_hash()
            if request_hash != expected:
                bad_hash.append(request_hash[:12])
                continue
            if record.get("body_file"):
                latest[request_hash] = record
        if wrong_dataset:
            self.findings.append(Finding("manifest", ERROR,
                                         f"manifest line(s) for a dataset other than {spec.name!r}", wrong_dataset))
        if bad_hash:
            self.findings.append(Finding("integrity", ERROR,
                                         "request hash does not match the recorded path and parameters",
                                         len(bad_hash), tuple(bad_hash[:_MAX_EXAMPLES])))
        missing: list[str] = []
        named: set[str] = set()
        for request_hash, record in latest.items():
            rel = str(record["body_file"])
            path = self.ingest_dir / rel
            named.add(path.name)
            if Path(rel).parent.name != RESPONSES_DIR or not path.is_file():
                missing.append(rel)
                continue
            self.entries.append(Entry(request_hash, dict(record.get("params") or {}), str(record.get("ts_utc", "")),
                                      str(record.get("sha256", "")), path, _scope_id(spec, record.get("params") or {})))
        self.entries.sort(key=lambda e: (e.scope_id, e.request_hash))
        if missing:
            self.findings.append(Finding("integrity", ERROR, "response file named in the manifest is not on disk",
                                         len(missing), tuple(missing[:_MAX_EXAMPLES])))
        responses = self.ingest_dir / RESPONSES_DIR
        stray = sorted(p.name for p in responses.iterdir()
                       if p.is_file() and p.name not in named and not p.name.endswith(".tmp")
                       ) if responses.is_dir() else []
        if stray:
            self.findings.append(Finding("integrity", ERROR, "file in responses/ with no manifest line",
                                         len(stray), tuple(stray[:_MAX_EXAMPLES])))
        require_local([e.path for e in self.entries], root=self.ingest_dir, download_flag="--hydrate")

    # -- bodies --------------------------------------------------------------------
    def read(self, entry: Entry) -> bytes:
        """The decoded body, verified against the manifest hash."""
        try:
            body = gzip.decompress(entry.path.read_bytes())
        except (OSError, EOFError, gzip.BadGzipFile, zlib.error) as exc:
            raise IngestCorrupt(f"{entry.path.name}: unreadable ({type(exc).__name__})") from exc
        if hashlib.sha256(body).hexdigest() != entry.sha256:
            raise IngestCorrupt(f"{entry.path.name}: content does not match the manifest SHA-256")
        return body

    def landed(self, entry: Entry, body: bytes) -> LandedResponse:
        try:
            retrieved = datetime.fromisoformat(entry.retrieved_at)
        except ValueError as exc:
            raise IngestCorrupt(f"{entry.path.name}: manifest timestamp {entry.retrieved_at!r} is not a time") from exc
        if retrieved.tzinfo is None:
            retrieved = retrieved.replace(tzinfo=UTC)
        try:
            records = parse_records(body, self.spec.content_type)
        except ValueError as exc:
            raise IngestCorrupt(f"{entry.path.name}: {exc}") from exc
        return LandedResponse(entry.request_hash, entry.params, retrieved,
                              f"{self.ingest_ref}#{entry.request_hash}", tuple(records), entry.scope_id)

    def responses(self) -> Iterator[LandedResponse]:
        """Every accepted response, verified. Raises ``IngestCorrupt`` at the first bad file."""
        for entry in self.entries:
            yield self.landed(entry, self.read(entry))

    def fingerprint(self) -> str:
        """Identity of the landed content: the set of (request hash, body hash) pairs."""
        lines = sorted(f"{e.request_hash}:{e.sha256}" for e in self.entries)
        return hashlib.sha256("\n".join(lines).encode()).hexdigest()

    def structural_errors(self) -> list[Finding]:
        return [f for f in self.findings if f.severity == ERROR]


# ── completeness: replay the paging rules over what is on disk ────────────────
def _derive_scopes(view: IngestView) -> list[dict[str, Any]]:
    """The scope items this ingest was asked for, recovered from the manifest (including
    requests that failed and were never fetched again)."""
    spec = view.spec
    scopes: dict[str, dict[str, Any]] = {}
    for record in view.records:
        params = record.get("params")
        if record.get("dataset") != spec.name or not isinstance(params, dict):
            continue
        scope = {k: params.get(k) for k in spec.scope}
        if spec.paging == "date_window":
            scope[spec.from_param] = params.get(spec.from_param)
            key = json.dumps(scope, sort_keys=True, default=str)
            upper = str(params.get(spec.to_param) or "")
            known = scopes.setdefault(key, {**scope, spec.to_param: upper})
            if upper > str(known[spec.to_param]):  # ISO dates sort as text
                known[spec.to_param] = upper
        else:
            scopes.setdefault(json.dumps(scope, sort_keys=True, default=str), scope)
    return [scopes[k] for k in sorted(scopes)]


def _replay(view: IngestView, unreadable: set[str]) -> tuple[list[dict[str, Any]], int, int, int]:
    """Run ``fetch_paged`` against the files on disk. Returns (incomplete, complete, empty, rows)."""
    spec = view.spec
    by_hash = {e.request_hash: e for e in view.entries}
    # A declared end-of-list status is the one refusal that is part of a complete fetch. It leaves
    # no response file, so it is replayed from the manifest: the LATEST line for that request.
    last_status: dict[str, Any] = {}
    last_text: dict[str, str] = {}
    for record in view.records:
        request_hash = str(record.get("request_hash", ""))
        last_status[request_hash] = None if record.get("body_file") else record.get("status")
        last_text[request_hash] = "" if record.get("body_file") else str(record.get("error_excerpt") or "")

    def get(request: FetchRequest) -> RawResponse:
        request_hash = request.request_hash()
        entry = by_hash.get(request_hash)
        if entry is None and spec.end_of_list_status is not None and last_status.get(request_hash) == spec.end_of_list_status:
            return RawResponse(spec.end_of_list_status, {}, last_text.get(request_hash, "").encode(), 0, False, 0.0)
        if entry is None or entry.request_hash in unreadable:
            return RawResponse(None, {}, b"", 0, False, 0.0, error="response_not_on_disk")
        try:
            return RawResponse(200, {}, view.read(entry), 0, False, 0.0)
        except IngestCorrupt:
            return RawResponse(None, {}, b"", 0, False, 0.0, error="response_not_on_disk")

    try:
        today = date.fromisoformat(view.ingest_dir.name.removeprefix("ingest_date="))
    except ValueError:
        today = None
    incomplete: list[dict[str, Any]] = []
    complete = empty = rows = 0
    for scope in _derive_scopes(view):
        try:
            result = fetch_paged(spec, scope, get, today=today)
        except ProviderError as exc:
            incomplete.append({"scope": scope, "reason": f"cannot_replay: {exc}"})
            continue
        rows += result.total_rows
        if result.complete:
            complete += 1
            empty += result.total_rows == 0
        else:
            incomplete.append({"scope": scope, "reason": result.reason.replace("transport_error: ", "")})
    return incomplete, complete, empty, rows


# ── built-in checks ───────────────────────────────────────────────────────────
def _is_null(value: Any) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


def _parses(value: Any, kind: str) -> bool:
    if kind == "string":
        return isinstance(value, str)
    if kind == "boolean":
        return isinstance(value, bool) or (isinstance(value, str) and value.strip().lower() in ("true", "false"))
    if kind in ("number", "integer"):
        if isinstance(value, bool):
            return False
        try:
            number = float(value)
        except (TypeError, ValueError):
            return False
        return math.isfinite(number) and (kind == "number" or number.is_integer())
    if not isinstance(value, str):
        return False
    try:
        if kind == "date":
            return len(value) == 10 and date.fromisoformat(value) is not None
        if kind == "datetime":
            return datetime.fromisoformat(value) is not None
    except ValueError:
        return False
    return False


class RequiredFields:
    name = "required_fields"

    def __init__(self, spec: DatasetSpec):
        self._required = spec.required_fields
        self._absent: dict[str, int] = {}
        self._null: dict[str, int] = {}

    def feed(self, resp: LandedResponse) -> None:
        for row in resp.records:
            for name in self._required:
                if name not in row:
                    self._absent[name] = self._absent.get(name, 0) + 1
                elif _is_null(row[name]):
                    self._null[name] = self._null.get(name, 0) + 1

    def finish(self) -> list[Finding]:
        out = []
        if self._absent:
            out.append(Finding(self.name, ERROR, "required field absent from rows (schema drift)",
                               sum(self._absent.values()),
                               tuple(f"{k}: {v} row(s)" for k, v in sorted(self._absent.items()))))
        if self._null:
            out.append(Finding(self.name, WARN, "required field present but empty",
                               sum(self._null.values()),
                               tuple(f"{k}: {v} row(s)" for k, v in sorted(self._null.items()))))
        return out


class FieldTypes:
    name = "field_types"

    def __init__(self, spec: DatasetSpec):
        self._types = dict(spec.field_types)
        self._bad: dict[str, int] = {}
        self._examples: dict[str, str] = {}

    def feed(self, resp: LandedResponse) -> None:
        for row in resp.records:
            for name, kind in self._types.items():
                value = row.get(name)
                if _is_null(value) or _parses(value, kind):
                    continue
                self._bad[name] = self._bad.get(name, 0) + 1
                self._examples.setdefault(name, f"{name} ({kind}): {str(value)[:40]!r}")

    def finish(self) -> list[Finding]:
        if not self._bad:
            return []
        return [Finding(self.name, ERROR, "value does not parse as its declared type",
                        sum(self._bad.values()), tuple(self._examples[k] for k in sorted(self._examples)))]


class FieldInventory:
    """Records every field seen. Fields the catalog does not declare are listed, never fatal."""

    name = "fields"

    def __init__(self, spec: DatasetSpec):
        self._declared = set(spec.required_fields) | set(spec.field_types)
        self.present: dict[str, int] = {}
        self.non_null: dict[str, int] = {}

    def feed(self, resp: LandedResponse) -> None:
        for row in resp.records:
            for name, value in row.items():
                self.present[name] = self.present.get(name, 0) + 1
                if not _is_null(value):
                    self.non_null[name] = self.non_null.get(name, 0) + 1

    def table(self) -> dict[str, dict[str, Any]]:
        return {name: {"present": self.present[name], "non_null": self.non_null.get(name, 0),
                       "declared": name in self._declared} for name in sorted(self.present)}

    def finish(self) -> list[Finding]:
        extra = sorted(set(self.present) - self._declared)
        if not extra:
            return []
        return [Finding(self.name, INFO, "fields not declared in the catalog (recorded, not checked)",
                        len(extra), tuple(extra[:40]))]


class SymbolMatchesRequest:
    name = "symbol_matches_request"

    def __init__(self, spec: DatasetSpec):
        self._count = 0
        self._examples: list[str] = []

    def feed(self, resp: LandedResponse) -> None:
        asked = resp.params.get("symbol")
        if asked is None:
            return
        for row in resp.records:
            got = row.get("symbol")
            if got is not None and got != asked:
                self._count += 1
                if len(self._examples) < _MAX_EXAMPLES:
                    self._examples.append(f"asked {asked}, got {got}")

    def finish(self) -> list[Finding]:
        if not self._count:
            return []
        return [Finding(self.name, ERROR, "a row carries a different symbol from the one requested",
                        self._count, tuple(self._examples))]


class DuplicateDates:
    """Date-windowed series only: one row per date within a scope item, across all its pages."""

    name = "duplicate_dates"

    def __init__(self, spec: DatasetSpec):
        self._field = spec.date_field
        self._active = spec.paging == "date_window"
        self._scope: str | None = None
        self._seen: set[Any] = set()
        self._count = 0
        self._examples: list[str] = []

    def feed(self, resp: LandedResponse) -> None:
        if not self._active:
            return
        if resp.scope_id != self._scope:  # responses arrive grouped by scope item
            self._scope, self._seen = resp.scope_id, set()
        for row in resp.records:
            day = row.get(self._field)
            if day in self._seen:
                self._count += 1
                if len(self._examples) < _MAX_EXAMPLES:
                    self._examples.append(f"{resp.scope_id} {day}")
            self._seen.add(day)

    def finish(self) -> list[Finding]:
        if not self._count:
            return []
        return [Finding(self.name, ERROR, "the same date appears more than once for one scope item",
                        self._count, tuple(self._examples))]


class DateRange:
    name = "date_range"

    def __init__(self, spec: DatasetSpec):
        self._field = spec.date_field
        self.oldest: str | None = None
        self.newest: str | None = None

    def feed(self, resp: LandedResponse) -> None:
        for row in resp.records:
            value = row.get(self._field)
            if isinstance(value, str) and _parses(value[:10], "date"):
                day = value[:10]
                self.oldest = day if self.oldest is None or day < self.oldest else self.oldest
                self.newest = day if self.newest is None or day > self.newest else self.newest

    def finish(self) -> list[Finding]:
        return []


BUILTIN_CHECKS: tuple[CheckFactory, ...] = (RequiredFields, FieldTypes, SymbolMatchesRequest, DuplicateDates)


# ── the gate ──────────────────────────────────────────────────────────────────
def _last_run(view: IngestView) -> list[Finding]:
    path = view.ingest_dir / SUMMARY_NAME
    try:
        summary = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return [Finding("last_run", WARN, f"no readable {SUMMARY_NAME}; cannot confirm the fetch run finished")]
    reasons = []
    if summary.get("stop_reason"):
        reasons.append(f"stopped: {summary['stop_reason']}")
    if summary.get("scopes_not_run"):
        reasons.append(f"{summary['scopes_not_run']} scope item(s) never requested")
    if summary.get("scopes_incomplete"):
        reasons.append(f"{len(summary['scopes_incomplete'])} scope item(s) incomplete")
    if reasons:
        return [Finding("last_run", ERROR, "the latest fetch run did not finish; rerun fetch to resume",
                        len(reasons), tuple(reasons))]
    return []


def _spec_sha256(spec: DatasetSpec) -> str:
    return hashlib.sha256(json.dumps(asdict(spec), sort_keys=True, default=str).encode()).hexdigest()


def build_report(spec: DatasetSpec, ingest_dir: Path, *, provider: str, ingest_ref: str,
                 extra_checks: Sequence[CheckFactory] = ()) -> dict[str, Any]:
    """Run every check and return the gate report. Writes nothing."""
    view = IngestView(spec, ingest_dir, ingest_ref=ingest_ref)
    findings = list(view.findings)
    checks: list[Check] = [factory(spec) for factory in (*BUILTIN_CHECKS, *extra_checks)]
    inventory, date_range = FieldInventory(spec), DateRange(spec)
    unreadable: dict[str, str] = {}
    rows = decoded = 0
    for entry in view.entries:
        try:
            body = view.read(entry)
            resp = view.landed(entry, body)
        except IngestCorrupt as exc:
            unreadable[entry.request_hash] = str(exc)
            continue
        rows += len(resp.records)
        decoded += len(body)
        for check in (*checks, inventory, date_range):
            check.feed(resp)
    if unreadable:
        findings.append(Finding("integrity", ERROR, "response file is corrupt or does not match its manifest hash",
                                len(unreadable), tuple(sorted(unreadable.values())[:_MAX_EXAMPLES])))
    for check in (*checks, inventory):
        findings.extend(check.finish())

    incomplete, complete, empty, replay_rows = _replay(view, set(unreadable))
    if incomplete:
        findings.append(Finding(
            "completeness", ERROR, "scope item(s) are not completely on disk",
            len(incomplete),
            tuple(f"{json.dumps(i['scope'], sort_keys=True, default=str)}: {i['reason']}"
                  for i in incomplete[:_MAX_EXAMPLES])))
    if empty:
        findings.append(Finding("no_data", WARN, "scope item(s) returned no rows — recorded as no data, never as coverage",
                                empty))
    if not rows and not view.structural_errors():
        findings.append(Finding("no_data", ERROR, "the ingest holds no rows at all"))
    findings.extend(_last_run(view))

    stamps = sorted(e.retrieved_at for e in view.entries if e.retrieved_at)
    order = {ERROR: 0, WARN: 1, INFO: 2}
    findings.sort(key=lambda f: (order.get(f.severity, 3), f.check, f.message))
    errors = sum(f.severity == ERROR for f in findings)
    return {
        "report_version": REPORT_VERSION,
        "provider": provider,
        "dataset": spec.name,
        "ingest": view.ingest_ref,
        "verdict": FAIL if errors else PASS,
        "errors": errors,
        "warnings": sum(f.severity == WARN for f in findings),
        "content_fingerprint": view.fingerprint(),
        "catalog_spec_sha256": _spec_sha256(spec),
        "counts": {  # nothing here may depend on reruns that landed nothing new (the report is hash-pinned)
            "responses": len(view.entries),
            "decoded_bytes": decoded,
            "rows": rows,
            "scope_items": complete + len(incomplete),
            "scope_items_complete": complete,
            "scope_items_empty": empty,
            "scope_items_incomplete": len(incomplete),
            "rows_by_paging_replay": replay_rows,
        },
        "retrieved": {"first": stamps[0] if stamps else None, "last": stamps[-1] if stamps else None},
        "date_range": {"field": spec.date_field, "oldest": date_range.oldest, "newest": date_range.newest},
        "checks_run": ["manifest", "integrity", "completeness", "no_data", "last_run",
                       *[c.name for c in checks], inventory.name],
        "findings": [asdict(f) | {"examples": list(f.examples)} for f in findings],
        "fields": inventory.table(),
    }


def render_markdown(report: Mapping[str, Any], *, report_sha256: str) -> str:
    """Human-readable gate report. Deterministic for a given report."""
    counts = report["counts"]
    lines = [
        f"# Gate report — {report['provider']} / {report['dataset']}",
        "",
        f"**Verdict: {report['verdict']}** ({report['errors']} error(s), {report['warnings']} warning(s))",
        "",
        "| | |",
        "|---|---|",
        f"| Ingest | `{report['ingest']}` |",
        f"| Retrieved (UTC) | {report['retrieved']['first']} to {report['retrieved']['last']} |",
        f"| Responses on disk | {counts['responses']} ({counts['decoded_bytes']:,} decoded bytes) |",
        f"| Rows | {counts['rows']:,} |",
        f"| Scope items | {counts['scope_items']} — {counts['scope_items_complete']} complete "
        f"({counts['scope_items_empty']} of them with no data), {counts['scope_items_incomplete']} incomplete |",
    ]
    if report["date_range"]["oldest"]:
        lines.append(f"| `{report['date_range']['field']}` range | {report['date_range']['oldest']} to "
                     f"{report['date_range']['newest']} |")
    lines += [
        f"| Content fingerprint | `{report['content_fingerprint']}` |",
        f"| Report SHA-256 (`{REPORT_JSON}`) | `{report_sha256}` |",
        "",
        "## Findings",
        "",
    ]
    if report["findings"]:
        lines += ["| Severity | Check | Finding | Count | Examples |", "|---|---|---|---|---|"]
        for f in report["findings"]:
            examples = "; ".join(str(e).replace("|", "\\|") for e in f["examples"])
            lines.append(f"| {f['severity']} | {f['check']} | {f['message']} | {f['count'] or ''} | {examples} |")
    else:
        lines.append("None.")
    lines += ["", "Checks run: " + ", ".join(report["checks_run"]) + ".", "", "## Fields seen", "",
              "| Field | Rows with it | Non-empty | Declared in catalog |", "|---|---|---|---|"]
    for name, info in report["fields"].items():
        lines.append(f"| `{name}` | {info['present']:,} | {info['non_null']:,} | {'yes' if info['declared'] else ''} |")
    lines += [
        "",
        "## What this report means",
        "",
        "- It checks that what landed is intact, complete and shaped as the catalog declares.",
        "  It does not check that the provider's values are correct.",
        "- A PASS promotes nothing. The data stays LOW trust in quarantine until a human",
        "  approves the dataset in the provider registry, citing this report's path and SHA-256.",
        "- Validating a changed ingest produces a different report, which needs its own approval.",
        "",
    ]
    return "\n".join(lines)


def validate_ingest(spec: DatasetSpec, ingest_dir: Path, *, provider: str, ingest_ref: str,
                    extra_checks: Sequence[CheckFactory] = ()) -> dict[str, Any]:
    """Build the gate report and write ``_gate_report.json`` / ``.md`` next to the ingest."""
    ingest_dir = Path(ingest_dir)
    if not ingest_dir.is_dir():
        raise ProviderError(f"no ingest directory {ingest_dir}; fetch the dataset first")
    report = build_report(spec, ingest_dir, provider=provider, ingest_ref=ingest_ref, extra_checks=extra_checks)
    payload = (json.dumps(report, indent=2, sort_keys=True, default=str) + "\n").encode()
    digest = hashlib.sha256(payload).hexdigest()
    _atomic_write(ingest_dir / REPORT_JSON, payload)
    _atomic_write(ingest_dir / REPORT_MD, render_markdown(report, report_sha256=digest).encode())
    return report | {"report_path": str(ingest_dir / REPORT_JSON), "report_sha256": digest}


def load_report(ingest_dir: Path) -> tuple[dict[str, Any], str] | None:
    """The stored gate report and its SHA-256, or None if there is none."""
    path = Path(ingest_dir) / REPORT_JSON
    require_local([path], root=ingest_dir, download_flag="--hydrate")
    try:
        payload = path.read_bytes()
        report = json.loads(payload)
    except (OSError, ValueError):
        return None
    return (report, hashlib.sha256(payload).hexdigest()) if isinstance(report, dict) else None

