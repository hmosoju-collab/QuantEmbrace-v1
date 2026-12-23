"""Endpoint catalog: what each provider dataset is and how it must be paged (story E09-S2).

A catalog is a TOML file (parsed with the standard library) with one table per
dataset. It records, for every dataset we use, the endpoint path, the fixed and
scope-supplied parameters, the paging style, the row cap the provider is known
to apply, the fields a row must carry, and the content type.

Why row caps live here: FMP truncates silently. A 1990-to-today daily-price
request returns only the latest 5,000 rows with HTTP 200 (probe, 2026-12-21).
The paging layer (``paging.py``) refuses to treat a response at the cap as
complete, and it can only do that if the cap is declared.

Unknown keys are rejected, so a typo cannot silently disable a cap.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
import re
import tomllib
from typing import Any

from backtesting.providers.base import FetchRequest, ProviderConfigError

PAGING_STYLES = ("none", "page", "date_window")
CONTENT_TYPES = ("json", "csv")
SCHEMA_VERSION = 1
_NAME_RE = re.compile(r"^[a-z][a-z0-9_]*$")
_PATH_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9/_\-]*$")
_ALLOWED_KEYS = frozenset({
    "path", "markets", "scope", "params", "paging", "row_cap", "page_size", "page_param",
    "limit_param", "max_pages", "from_param", "to_param", "date_field", "history_start",
    "required_fields", "field_types", "content_type", "cap_bytes", "evidence", "est_bytes", "est_requests",
    "end_of_list_status", "end_of_list_text", "min_interval_s",
})
# Value types a field may be declared as (checked by ``validate``; story E09-S5).
FIELD_TYPES = ("string", "number", "integer", "date", "datetime", "boolean")


class CatalogError(ProviderConfigError):
    """The catalog file, or a request built from it, is invalid."""


@dataclass(frozen=True)
class DatasetSpec:
    name: str
    path: str
    markets: tuple[str, ...]
    scope: tuple[str, ...] = ()  # scope keys the caller must supply; each becomes a request param
    params: Mapping[str, Any] = field(default_factory=dict)  # fixed params
    paging: str = "none"
    row_cap: int | None = None  # rows at which the provider is known to truncate
    page_size: int | None = None  # "page" style: rows asked per page (also sent as limit_param)
    page_param: str = "page"
    limit_param: str | None = "limit"  # None: the endpoint takes no page-size parameter
    max_pages: int = 50  # hard ceiling on requests for one paged fetch
    # "page" style only: an HTTP status the provider is KNOWN to answer with once the pages run out
    # (seen and recorded in ``evidence``). Accepted as the end only after at least one page with rows.
    end_of_list_status: int | None = None
    end_of_list_text: str | None = None  # …and only when the refusal's body contains this text
    from_param: str = "from"
    to_param: str = "to"
    date_field: str = "date"
    history_start: date | None = None  # "date_window" style: default lower bound
    required_fields: tuple[str, ...] = ()
    field_types: Mapping[str, str] = field(default_factory=dict)  # field -> one of FIELD_TYPES
    content_type: str = "json"
    cap_bytes: int = 25 * 1024 * 1024
    evidence: str = ""  # where the cap/paging facts come from
    est_bytes: int | None = None  # typical decoded bytes of ONE response (for planning)
    est_requests: int = 1  # typical requests per scope item (more than 1 when paged)
    # Least seconds between two requests of this dataset (on top of the adapter's pace): endpoints the
    # provider rate-limits separately, e.g. FMP bulk files (HTTP 429 "Limit Reach" after one call, 2026-12-22).
    min_interval_s: float = 0.0

    def request(self, scope: Mapping[str, Any], extra: Mapping[str, Any] | None = None) -> FetchRequest:
        """Build one request: fixed params, then the required scope keys, then paging params."""
        missing = [k for k in self.scope if scope.get(k) in (None, "")]
        if missing:
            raise CatalogError(f"dataset {self.name!r}: scope is missing {missing}")
        params: dict[str, Any] = dict(self.params)
        params.update({k: scope[k] for k in self.scope})
        params.update(extra or {})
        return FetchRequest(self.name, self.path, params, self.cap_bytes)


def _spec_from_table(name: str, table: Mapping[str, Any]) -> DatasetSpec:
    def bad(msg: str) -> CatalogError:
        return CatalogError(f"catalog dataset {name!r}: {msg}")

    if not _NAME_RE.match(name):
        raise bad("name must be lower_snake_case")
    unknown = sorted(set(table) - _ALLOWED_KEYS)
    if unknown:
        raise bad(f"unknown keys {unknown}")
    path = table.get("path")
    if not isinstance(path, str) or not _PATH_RE.match(path):
        raise bad("path must be a relative endpoint path without query or leading slash")
    markets = tuple(table.get("markets", ()))
    if not markets:
        raise bad("markets must list at least one market")
    paging = table.get("paging", "none")
    if paging not in PAGING_STYLES:
        raise bad(f"paging must be one of {PAGING_STYLES}")
    content_type = table.get("content_type", "json")
    if content_type not in CONTENT_TYPES:
        raise bad(f"content_type must be one of {CONTENT_TYPES}")
    for key in ("row_cap", "page_size", "max_pages", "cap_bytes", "est_bytes", "est_requests"):
        value = table.get(key)
        if value is not None and (not isinstance(value, int) or isinstance(value, bool) or value <= 0):
            raise bad(f"{key} must be a positive integer")
    min_interval = table.get("min_interval_s", 0)
    if isinstance(min_interval, bool) or not isinstance(min_interval, (int, float)) or not 0 <= min_interval <= 3600:
        raise bad("min_interval_s must be a number of seconds from 0 to 3600")
    history_start = table.get("history_start")
    if history_start is not None and not isinstance(history_start, date):
        raise bad("history_start must be a TOML date (YYYY-MM-DD, unquoted)")
    limit_param = table.get("limit_param", "limit")
    if limit_param == "":
        limit_param = None

    if paging == "date_window":
        if table.get("row_cap") is None:
            raise bad("date_window paging needs row_cap (a missing cap would hide truncation)")
        if history_start is None:
            raise bad("date_window paging needs history_start")
    if paging == "page" and limit_param is not None and table.get("page_size") is None:
        raise bad("page paging with a limit parameter needs page_size")
    if paging != "page" and table.get("page_size") is not None:
        raise bad("page_size is only meaningful with page paging")
    end_status = table.get("end_of_list_status")
    if end_status is not None:
        if paging != "page":
            raise bad("end_of_list_status is only meaningful with page paging")
        if (not isinstance(end_status, int) or isinstance(end_status, bool) or not 400 <= end_status <= 499
                or end_status in (401, 402, 403, 429)):
            raise bad("end_of_list_status must be a 4xx status other than 401, 402, 403 and 429 "
                      "(a refused key or plan and a rate limit are never the end of a list)")
        text = table.get("end_of_list_text")
        if not isinstance(text, str) or not text.strip():
            raise bad("end_of_list_status needs end_of_list_text: the provider's message for the end of the list, "
                      "so that a different error with the same status is not taken for it")
    elif table.get("end_of_list_text") is not None:
        raise bad("end_of_list_text is only meaningful with end_of_list_status")

    scope = tuple(table.get("scope", ()))
    params = dict(table.get("params", {}))
    # Parameters the paging layer sets itself must not also be fixed params (or, for page
    # paging, scope keys): a fixed value would silently defeat the paging.
    page_param = table.get("page_param", "page")
    from_param = table.get("from_param", "from")
    to_param = table.get("to_param", "to")
    clash: list[str] = []
    if paging == "page":
        owned = {page_param} | ({limit_param} if limit_param else set())
        clash = sorted((set(params) | set(scope)) & owned)
    elif paging == "date_window":
        clash = sorted(set(params) & {from_param, to_param})
    if clash:
        raise bad(f"{clash} are set by the paging layer and must not be fixed here")
    overlap = sorted(set(scope) & set(params))
    if overlap:
        raise bad(f"{overlap} appear in both scope and params")
    field_types = table.get("field_types", {})
    if not isinstance(field_types, dict):
        raise bad("field_types must be a table of field = type")
    wrong = sorted(f"{k}={v!r}" for k, v in field_types.items() if v not in FIELD_TYPES)
    if wrong:
        raise bad(f"field_types {wrong}: each type must be one of {FIELD_TYPES}")

    kwargs: dict[str, Any] = {
        "name": name,
        "path": path,
        "markets": markets,
        "scope": scope,
        "params": params,
        "paging": paging,
        "row_cap": table.get("row_cap"),
        "page_size": table.get("page_size"),
        "limit_param": limit_param,
        "history_start": history_start,
        "required_fields": tuple(table.get("required_fields", ())),
        "field_types": dict(field_types),
        "content_type": content_type,
        "evidence": str(table.get("evidence", "")),
        "min_interval_s": float(min_interval),
    }
    for key in ("page_param", "max_pages", "from_param", "to_param", "date_field", "cap_bytes", "est_bytes", "est_requests",
                "end_of_list_status", "end_of_list_text"):
        if key in table:
            kwargs[key] = table[key]
    return DatasetSpec(**kwargs)


def load_catalog(path: Path) -> dict[str, DatasetSpec]:
    """Parse and validate a catalog file. Any defect raises ``CatalogError``."""
    try:
        raw = tomllib.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise CatalogError(f"cannot read catalog {path}: {exc}") from exc
    if raw.get("schema_version") != SCHEMA_VERSION:
        raise CatalogError(f"catalog {path}: schema_version must be {SCHEMA_VERSION}")
    extra = sorted(set(raw) - {"schema_version", "provider", "datasets"})
    if extra:
        raise CatalogError(f"catalog {path}: unknown top-level keys {extra}")
    datasets = raw.get("datasets")
    if not isinstance(datasets, dict) or not datasets:
        raise CatalogError(f"catalog {path}: no [datasets.*] tables")
    return {name: _spec_from_table(name, table) for name, table in datasets.items()}
