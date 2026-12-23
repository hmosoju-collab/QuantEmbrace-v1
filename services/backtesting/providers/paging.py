"""Paging layer: fetch a dataset completely, or say plainly that it is incomplete (story E09-S2).

Three styles, declared per dataset in the catalog:

    none         one request. If the response has as many rows as the declared
                 row cap, it is flagged INCOMPLETE — there is no further page to ask for.
    page         page = 0, 1, 2 … until a page is short or empty — or, only where the
                 catalog declares ``end_of_list_status`` for the dataset, until the provider
                 answers with that status after at least one page that held rows.
    date_window  for daily series the provider truncates to the LATEST ``row_cap``
                 rows of the requested window. Walk backwards: after a page at the
                 cap, ask again with ``to`` = (oldest date seen minus one day), until a
                 page is below the cap, empty, or the lower bound is reached.

Rules that never bend:
    * a response at exactly the row cap is never accepted as complete on its own
    * any non-200, transport error, error body, byte-cap truncation or unparseable
      body ends the fetch as INCOMPLETE with the reason recorded
    * ``max_pages`` is a hard ceiling; hitting it is INCOMPLETE
    * the layer performs no I/O itself — the caller supplies ``get`` (which owns
      retry, budget, checkpointing and persistence) and inspects the result,
      including a 429 on the last page

``date_window`` is for daily data. If a capped page holds a single date the window
cannot shrink, and the fetch is flagged INCOMPLETE instead of looping.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
import csv
from dataclasses import dataclass, field
from datetime import date, timedelta
import io
import json
from typing import Any

from backtesting.providers.base import FetchRequest
from backtesting.providers.catalog import CatalogError, DatasetSpec
from backtesting.providers.transport import RawResponse

Getter = Callable[[FetchRequest], RawResponse]
_ERROR_KEYS = ("Error Message", "error", "message", "Information")


@dataclass
class PageInfo:
    """What one response contained. ``rows`` is None when it could not be counted."""

    request: FetchRequest
    status: int | None
    rows: int | None
    oldest: date | None = None
    newest: date | None = None
    problem: str | None = None  # why this page ended the fetch, if it did
    error_text: str = ""  # the start of a refused response's body (checked against end_of_list_text)


@dataclass
class PagedFetch:
    dataset: str
    complete: bool = False
    reason: str = ""
    pages: list[PageInfo] = field(default_factory=list)

    @property
    def total_rows(self) -> int:
        return sum(p.rows or 0 for p in self.pages)

    @property
    def requests_made(self) -> int:
        return len(self.pages)


def _to_day(value: Any) -> date | None:
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def inspect_body(resp: RawResponse, spec: DatasetSpec) -> tuple[int | None, date | None, date | None, str | None]:
    """Return (rows, oldest_date, newest_date, problem). Never raises on odd payloads."""
    if resp.error:
        return None, None, None, f"transport_error: {resp.error}"
    if resp.status != 200:
        return None, None, None, f"http_{resp.status}"
    if resp.truncated:
        return None, None, None, "truncated_at_byte_cap"
    text = resp.body.decode("utf-8", errors="replace")
    if spec.content_type == "csv":
        reader = csv.reader(io.StringIO(text))
        header = [c.strip().strip('"') for c in next(reader, [])]
        if not header:
            return 0, None, None, None
        idx = header.index(spec.date_field) if spec.date_field in header else None
        rows, days = 0, []
        for row in reader:
            if not row:
                continue
            rows += 1
            if idx is not None and idx < len(row):
                day = _to_day(row[idx].strip('"'))
                if day:
                    days.append(day)
        return rows, (min(days) if days else None), (max(days) if days else None), None
    if not text.strip():
        return 0, None, None, None
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return None, None, None, "unparseable_body"
    if isinstance(data, dict):
        for key in _ERROR_KEYS:
            if isinstance(data.get(key), str):
                return None, None, None, f"error_body: {data[key][:160]}"
        data = [data]
    if not isinstance(data, list):
        return None, None, None, "unexpected_json_shape"
    days = [d for d in (_to_day(r.get(spec.date_field)) for r in data if isinstance(r, dict)) if d]
    return len(data), (min(days) if days else None), (max(days) if days else None), None


def _page(spec: DatasetSpec, request: FetchRequest, get: Getter, result: PagedFetch) -> PageInfo:
    resp = get(request)
    rows, oldest, newest, problem = inspect_body(resp, spec)
    error_text = resp.body[:500].decode("utf-8", errors="replace") if problem else ""
    info = PageInfo(request, resp.status, rows, oldest, newest, problem, error_text)
    result.pages.append(info)
    return info


def _finish(result: PagedFetch, complete: bool, reason: str) -> PagedFetch:
    result.complete, result.reason = complete, reason
    return result


def fetch_paged(
    spec: DatasetSpec, scope: Mapping[str, Any], get: Getter, *, today: date | None = None
) -> PagedFetch:
    """Fetch one dataset for one scope, following its paging style to the end."""
    result = PagedFetch(spec.name)

    if spec.paging == "none":
        info = _page(spec, spec.request(scope), get, result)
        if info.problem:
            return _finish(result, False, info.problem)
        if spec.row_cap is not None and (info.rows or 0) >= spec.row_cap:
            return _finish(result, False, f"at_row_cap_{spec.row_cap}_no_further_page")
        return _finish(result, True, "single_request")

    if spec.paging == "page":
        for page_no in range(spec.max_pages):
            extra: dict[str, Any] = {spec.page_param: page_no}
            if spec.limit_param and spec.page_size:
                extra[spec.limit_param] = spec.page_size
            info = _page(spec, spec.request(scope, extra), get, result)
            if info.problem:
                if (spec.end_of_list_status is not None and info.status == spec.end_of_list_status
                        and spec.end_of_list_text is not None and spec.end_of_list_text in info.error_text
                        and page_no > 0 and all(p.rows for p in result.pages[:-1])):
                    return _finish(result, True, f"end_of_list_http_{info.status}")
                return _finish(result, False, info.problem)
            if not info.rows:
                return _finish(result, True, "empty_page")
            if spec.page_size and info.rows < spec.page_size:
                return _finish(result, True, "short_page")
        return _finish(result, False, f"max_pages_{spec.max_pages}_reached")

    if spec.paging == "date_window":
        lower = _to_day(scope.get(spec.from_param)) or spec.history_start
        upper = _to_day(scope.get(spec.to_param)) or today or date.today()
        if lower is None or spec.row_cap is None:
            raise CatalogError(f"dataset {spec.name!r}: date_window needs history_start and row_cap")
        if upper < lower:
            raise CatalogError(f"dataset {spec.name!r}: window end {upper} is before start {lower}")
        for _ in range(spec.max_pages):
            window = {spec.from_param: lower.isoformat(), spec.to_param: upper.isoformat()}
            info = _page(spec, spec.request(scope, window), get, result)
            if info.problem:
                return _finish(result, False, info.problem)
            if not info.rows:
                return _finish(result, True, "empty_page")
            if info.newest is not None and info.newest > upper:
                return _finish(result, False, "rows_newer_than_requested_window")
            if info.rows < spec.row_cap:
                return _finish(result, True, "below_row_cap")
            # At the cap: the provider may have dropped older rows. Ask for what lies before.
            if info.oldest is None:
                return _finish(result, False, "at_row_cap_without_dates")
            if info.oldest <= lower:
                return _finish(result, True, "reached_window_start")
            if info.oldest == info.newest:
                return _finish(result, False, "at_row_cap_within_one_date")
            upper = info.oldest - timedelta(days=1)
        return _finish(result, False, f"max_pages_{spec.max_pages}_reached")

    raise CatalogError(f"dataset {spec.name!r}: unknown paging style {spec.paging!r}")
