"""Pinned-host HTTP GET transport with a byte cap, plus a retry helper.

Behaviour (docs/fmp/09 §4, proven by the FMP probe):
    * one host only; the base URL must be on it and every request is re-checked
    * https only, except for a loopback host (tests)
    * redirects are refused, so a credential is never forwarded to another host
    * the credential goes in a header by default; query-parameter auth is the fallback
    * gzip is decoded; ``wire_bytes`` counts what crossed the network
    * a response larger than ``cap`` is cut at ``cap`` and marked ``truncated``
    * a transport failure is returned as ``RawResponse.error``, never raised

Retry rule (``get_with_retry``): retry on a transport error or 5xx, with
exponential backoff and jitter; never retry a 4xx. A 429 is returned after ONE
attempt — the caller records it and stops the job (``ensure_not_rate_limited``).
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
import random
import time
from typing import Any
import urllib.error
import urllib.parse
import urllib.request
import zlib

from backtesting.providers.base import ProviderConfigError, ProviderStop

_LOOPBACK = frozenset({"127.0.0.1", "localhost", "::1"})
_CHUNK = 65536


@dataclass
class RawResponse:
    status: int | None
    headers: dict[str, str]
    body: bytes
    wire_bytes: int
    truncated: bool
    elapsed_s: float
    error: str | None = None

    @property
    def rate_limited(self) -> bool:
        return self.status == 429

    @property
    def retryable(self) -> bool:
        return self.error is not None or (self.status is not None and self.status >= 500)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None  # a 3xx surfaces as an HTTPError; nothing is forwarded to another host


class HttpTransport:
    """GET against one pinned host. ``auth`` is ``"header"`` or ``"query"`` and may be switched."""

    def __init__(
        self,
        *,
        host: str,
        base_url: str,
        secret: str,
        auth: str = "header",
        auth_name: str = "apikey",
        user_agent: str = "qe-provider/1",
        timeout_s: float = 45.0,
    ):
        parts = urllib.parse.urlsplit(base_url)
        if parts.hostname != host:
            raise ProviderConfigError(f"base URL host {parts.hostname!r} is not the pinned host {host!r}")
        if parts.scheme != "https" and host not in _LOOPBACK:
            raise ProviderConfigError("only https is allowed for a non-loopback host")
        if not base_url.endswith("/"):
            raise ProviderConfigError("base URL must end with '/'")
        if auth not in ("header", "query"):
            raise ProviderConfigError(f"unknown auth style {auth!r}")
        if not secret:
            raise ProviderConfigError("empty credential")
        self.host = host
        self.base_url = base_url
        self.auth = auth
        self.auth_name = auth_name
        self.user_agent = user_agent
        self.timeout_s = timeout_s
        self._secret = secret
        self._opener = urllib.request.build_opener(_NoRedirect)

    def __repr__(self) -> str:  # never show the credential
        return f"HttpTransport(host={self.host!r}, auth={self.auth!r})"

    def get(self, path: str, params: Mapping[str, Any], cap: int) -> RawResponse:
        query = {k: v for k, v in params.items() if v is not None}
        if self.auth_name in query:
            raise ProviderStop(f"params must not carry the credential field {self.auth_name!r}")
        headers = {
            "Accept": "application/json, text/csv;q=0.9, */*;q=0.1",
            "Accept-Encoding": "gzip",
            "User-Agent": self.user_agent,
        }
        if self.auth == "header":
            headers[self.auth_name] = self._secret
        elif self.auth == "query":
            query[self.auth_name] = self._secret
        else:
            raise ProviderStop(f"unknown auth style {self.auth!r}")
        url = self.base_url + path + ("?" + urllib.parse.urlencode(query) if query else "")
        target = urllib.parse.urlsplit(url)
        if target.hostname != self.host or not url.startswith(self.base_url):
            raise ProviderStop("refusing to send a request outside the pinned host")
        request = urllib.request.Request(url, headers=headers, method="GET")
        started = time.monotonic()
        try:
            try:
                resp = self._opener.open(request, timeout=self.timeout_s)
            except urllib.error.HTTPError as exc:
                resp = exc
            status = getattr(resp, "status", None) or resp.getcode()
            resp_headers = dict(resp.headers.items())
            gz = "gzip" in resp_headers.get("Content-Encoding", "").lower()
            inflater = zlib.decompressobj(16 + zlib.MAX_WBITS) if gz else None
            body = bytearray()
            wire = 0
            truncated = False
            while True:
                chunk = resp.read(_CHUNK)
                if not chunk:
                    break
                wire += len(chunk)
                body += inflater.decompress(chunk) if inflater else chunk
                if len(body) > cap:
                    del body[cap:]
                    truncated = True
                    break
            resp.close()
            return RawResponse(
                status, resp_headers, bytes(body), wire, truncated, time.monotonic() - started
            )
        except (urllib.error.URLError, TimeoutError, OSError, zlib.error) as exc:
            reason = str(getattr(exc, "reason", exc)).replace(self._secret, "<REDACTED>")
            return RawResponse(
                None, {}, b"", 0, False, time.monotonic() - started, f"{type(exc).__name__}: {reason}"
            )


@dataclass(frozen=True)
class RetryPolicy:
    max_attempts: int = 3
    base_delay_s: float = 1.0
    max_delay_s: float = 30.0
    jitter: float = 0.25  # each delay is multiplied by 1 + jitter * U[0, 1)

    def delay(self, failed_attempts: int, rand: float) -> float:
        return min(self.max_delay_s, self.base_delay_s * 2 ** (failed_attempts - 1)) * (
            1 + self.jitter * rand
        )


def get_with_retry(
    transport: Any,
    path: str,
    params: Mapping[str, Any],
    cap: int,
    *,
    policy: RetryPolicy = RetryPolicy(),  # frozen dataclass, safe as a default
    sleep: Callable[[float], None] = time.sleep,
    rng: Callable[[], float] = random.random,
) -> tuple[RawResponse, int]:
    """GET with retry on transport errors and 5xx. Returns (last response, attempts made)."""
    attempts = 0
    while True:
        attempts += 1
        resp = transport.get(path, dict(params), cap)
        if not resp.retryable or attempts >= policy.max_attempts:
            return resp, attempts
        sleep(policy.delay(attempts, rng()))


def ensure_not_rate_limited(resp: RawResponse) -> None:
    """Call after recording a response: a 429 stops the job; it is never retried automatically."""
    if resp.rate_limited:
        raise ProviderStop("HTTP 429 received — stopping; do not auto-resume")
