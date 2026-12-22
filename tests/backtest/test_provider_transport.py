"""Tests for the provider package skeleton and transport (ADR-048, story E09-S1).

Covers: pinned host · https-only · redirects refused · header vs query auth ·
gzip · byte cap · 4xx bodies · timeouts · retry rule (5xx/transport error only;
never 4xx; a 429 is one attempt and stops the job) · credential loading and
redaction · the contract types · standard-library-only imports · the FMP probe
still passing its own self-test on the shared transport.

Offline: a loopback HTTP server only. Nothing here contacts FMP or reads a real key.

Run:  python -m pytest tests/backtest/test_provider_transport.py -q
"""

from __future__ import annotations

import gzip
import http.server
import json
from pathlib import Path
import socket
import subprocess
import sys
import threading
import time

import pytest

_REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_REPO / "services"))

from backtesting.providers.base import (  # noqa: E402
    FetchRequest,
    ProviderAdapter,
    ProviderConfigError,
    ProviderStop,
)
from backtesting.providers.credentials import REDACTED, Redactor, load_secret  # noqa: E402
from backtesting.providers.fmp import (  # noqa: E402
    BASE_URL,
    HOST,
    KEY_NAME,
    FmpAdapter,
    make_transport,
)
from backtesting.providers.transport import (  # noqa: E402
    HttpTransport,
    RawResponse,
    RetryPolicy,
    ensure_not_rate_limited,
    get_with_retry,
)

KEY = "UNIT-TEST-KEY-0123456789"


class _Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):  # keep test output quiet
        pass

    def do_GET(self):
        srv = self.server
        srv.seen.append({"path": self.path, "apikey": self.headers.get("apikey")})
        route = self.path.split("?", 1)[0].rsplit("/", 1)[-1]
        headers: dict[str, str] = {}
        status, body = 200, b"[]"
        if route == "gz":
            body = gzip.compress(json.dumps([{"symbol": "X", "v": i} for i in range(5000)]).encode())
            headers = {"Content-Encoding": "gzip", "X-RateLimit-Limit": "3000"}
        elif route == "deny":
            status, body = 402, b'{"Error Message": "not available under your current subscription"}'
        elif route == "echo":
            status, body = 401, json.dumps({"Error Message": f"Invalid API KEY {KEY}"}).encode()
        elif route == "redir":
            status, body = 302, b""
            headers = {"Location": srv.redirect_to}
        elif route == "limited":
            status, body = 429, b"{}"
        elif route == "flaky":
            srv.flaky_hits += 1
            status, body = (500, b"oops") if srv.flaky_hits <= srv.flaky_failures else (200, b'[{"ok": 1}]')
        elif route == "slow":
            time.sleep(1.0)
        self.send_response(status)
        for k, v in headers.items():
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass


def _serve():
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    srv.seen, srv.flaky_hits, srv.flaky_failures, srv.redirect_to = [], 0, 2, ""
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


@pytest.fixture
def server():
    srv = _serve()
    yield srv
    srv.shutdown()
    srv.server_close()


def _transport(srv, **kw) -> HttpTransport:
    return HttpTransport(
        host="127.0.0.1", base_url=f"http://127.0.0.1:{srv.server_port}/stable/", secret=KEY, **kw
    )


# ── transport ────────────────────────────────────────────────────────────────
def test_gzip_is_decoded_and_wire_bytes_counted(server):
    resp = _transport(server).get("gz", {"symbol": "X"}, 10**7)
    assert resp.status == 200 and resp.error is None and not resp.truncated
    assert len(json.loads(resp.body)) == 5000
    assert 0 < resp.wire_bytes < len(resp.body)
    assert resp.headers.get("X-RateLimit-Limit") == "3000"


def test_byte_cap_truncates_and_flags(server):
    resp = _transport(server).get("gz", {}, 1000)
    assert resp.truncated and len(resp.body) == 1000


def test_4xx_body_is_returned_not_raised(server):
    resp = _transport(server).get("deny", {}, 10**6)
    assert resp.status == 402 and resp.error is None
    assert b"subscription" in resp.body and not resp.retryable


def test_redirect_is_refused_and_credential_not_forwarded(server):
    other = _serve()
    try:
        server.redirect_to = f"http://127.0.0.1:{other.server_port}/steal"
        resp = _transport(server).get("redir", {}, 10**6)
        assert resp.status == 302
        assert other.seen == []  # the redirect target was never contacted
    finally:
        other.shutdown()
        other.server_close()


def test_header_auth_keeps_the_key_out_of_the_url(server):
    _transport(server).get("plain", {"a": 1}, 10**6)
    seen = server.seen[-1]
    assert seen["apikey"] == KEY and KEY not in seen["path"] and "apikey" not in seen["path"]


def test_query_auth_fallback_and_switching(server):
    t = _transport(server)
    t.auth = "query"
    t.get("plain", {"a": 1}, 10**6)
    seen = server.seen[-1]
    assert seen["apikey"] is None and f"apikey={KEY}" in seen["path"]


def test_none_params_are_dropped_and_credential_param_is_rejected(server):
    t = _transport(server)
    t.get("plain", {"a": None, "b": 2}, 10**6)
    assert "a=" not in server.seen[-1]["path"] and "b=2" in server.seen[-1]["path"]
    with pytest.raises(ProviderStop):
        t.get("plain", {"apikey": "x"}, 10**6)


def test_timeout_is_an_error_not_an_exception(server):
    resp = _transport(server, timeout_s=0.2).get("slow", {}, 10**6)
    assert resp.status is None and resp.error and resp.retryable


def test_connection_failure_is_an_error_and_never_leaks_the_key():
    with socket.socket() as s:  # find a port with nothing listening
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    t = HttpTransport(host="127.0.0.1", base_url=f"http://127.0.0.1:{port}/stable/", secret=KEY, auth="query")
    resp = t.get("plain", {}, 10**6)
    assert resp.status is None and resp.error and KEY not in resp.error
    assert KEY not in repr(t)


def test_host_pin_and_scheme_rules():
    with pytest.raises(ProviderConfigError):
        HttpTransport(host="example.com", base_url="https://other.example/stable/", secret=KEY)
    with pytest.raises(ProviderConfigError):
        HttpTransport(host="example.com", base_url="http://example.com/stable/", secret=KEY)
    with pytest.raises(ProviderConfigError):
        HttpTransport(host="example.com", base_url="https://example.com/stable", secret=KEY)
    with pytest.raises(ProviderConfigError):
        HttpTransport(host="example.com", base_url="https://example.com/stable/", secret="")
    with pytest.raises(ProviderConfigError):
        HttpTransport(host="example.com", base_url="https://example.com/stable/", secret=KEY, auth="basic")


def test_host_pin_is_rechecked_per_request(server):
    t = _transport(server)
    t.host = "financialmodelingprep.com"  # simulate tampering after construction
    with pytest.raises(ProviderStop):
        t.get("plain", {}, 10)
    assert server.seen == []


# ── retry rule ───────────────────────────────────────────────────────────────
class _Scripted:
    def __init__(self, *responses: RawResponse):
        self.responses, self.calls = list(responses), 0

    def get(self, path, params, cap):
        self.calls += 1
        return self.responses[min(self.calls, len(self.responses)) - 1]


def _r(status=None, error=None):
    return RawResponse(status, {}, b"", 0, False, 0.0, error)


def test_retries_5xx_then_succeeds_with_growing_backoff():
    t, sleeps = _Scripted(_r(500), _r(503), _r(200)), []
    resp, attempts = get_with_retry(t, "p", {}, 10, sleep=sleeps.append, rng=lambda: 0.0)
    assert (resp.status, attempts, t.calls) == (200, 3, 3)
    assert sleeps == [1.0, 2.0]


def test_gives_up_after_max_attempts_and_returns_the_last_response():
    t, sleeps = _Scripted(_r(500)), []
    resp, attempts = get_with_retry(t, "p", {}, 10, sleep=sleeps.append, rng=lambda: 0.0)
    assert (resp.status, attempts, t.calls, len(sleeps)) == (500, 3, 3, 2)


def test_transport_errors_are_retried():
    t = _Scripted(_r(error="TimeoutError: timed out"), _r(200))
    resp, attempts = get_with_retry(t, "p", {}, 10, sleep=lambda _s: None)
    assert (resp.status, attempts) == (200, 2)


@pytest.mark.parametrize("status", [400, 401, 402, 403, 404, 429])
def test_4xx_is_never_retried(status):
    t = _Scripted(_r(status), _r(200))
    resp, attempts = get_with_retry(t, "p", {}, 10, sleep=lambda _s: pytest.fail("slept on a 4xx"))
    assert (resp.status, attempts, t.calls) == (status, 1, 1)


def test_429_is_one_attempt_and_stops_the_job(server):
    resp, attempts = get_with_retry(_transport(server), "limited", {}, 10**6, sleep=lambda _s: None)
    assert resp.rate_limited and attempts == 1
    with pytest.raises(ProviderStop):
        ensure_not_rate_limited(resp)
    ensure_not_rate_limited(_r(200))  # no-op otherwise


def test_retry_over_a_real_socket(server):
    resp, attempts = get_with_retry(_transport(server), "flaky", {}, 10**6, sleep=lambda _s: None)
    assert (resp.status, attempts, server.flaky_hits) == (200, 3, 3)


def test_backoff_is_capped_and_jittered():
    policy = RetryPolicy(max_attempts=10, base_delay_s=1.0, max_delay_s=5.0, jitter=0.5)
    assert policy.delay(1, 0.0) == 1.0 and policy.delay(3, 0.0) == 4.0
    assert policy.delay(9, 0.0) == 5.0 and policy.delay(1, 1.0) == 1.5


# ── credentials ──────────────────────────────────────────────────────────────
def test_redactor_scrubs_text_and_echoed_bodies(server):
    redact = Redactor(KEY)
    resp = _transport(server).get("echo", {}, 10**6)
    assert KEY.encode() in resp.body  # the server really did echo it
    cleaned, changed = redact.scrub(resp.body)
    assert changed and KEY.encode() not in cleaned and REDACTED.encode() in cleaned
    assert redact.scrub(b"nothing here") == (b"nothing here", False)
    assert KEY not in redact(f"url?apikey={KEY}") and KEY not in repr(redact)
    with pytest.raises(ProviderConfigError):
        Redactor("")


def test_load_secret_from_env_file_and_environment(tmp_path, monkeypatch):
    env = tmp_path / ".env"
    monkeypatch.delenv("X_TEST_SECRET", raising=False)
    env.write_text("OTHER=1\nexport X_TEST_SECRET='from-file-123456'\n")
    assert load_secret("X_TEST_SECRET", env) == "from-file-123456"
    env.write_text('X_TEST_SECRET="quoted-123456"\n')
    assert load_secret("X_TEST_SECRET", env) == "quoted-123456"
    monkeypatch.setenv("X_TEST_SECRET", "from-environment-1")
    assert load_secret("X_TEST_SECRET", env) == "from-environment-1"


def test_load_secret_missing_or_too_short_names_the_variable_not_the_value(tmp_path, monkeypatch):
    monkeypatch.delenv("X_TEST_SECRET", raising=False)
    with pytest.raises(ProviderConfigError, match="X_TEST_SECRET"):
        load_secret("X_TEST_SECRET", tmp_path / "absent.env")
    env = tmp_path / ".env"
    env.write_text("X_TEST_SECRET=short\n")
    with pytest.raises(ProviderConfigError) as err:
        load_secret("X_TEST_SECRET", env)
    assert "short" not in str(err.value)


# ── contract and FMP skeleton ────────────────────────────────────────────────
def test_request_hash_is_stable_and_order_independent():
    a = FetchRequest("us_splits", "splits", {"symbol": "AAPL", "limit": 5})
    b = FetchRequest("us_splits", "splits", {"limit": 5, "symbol": "AAPL"})
    c = FetchRequest("us_splits", "splits", {"symbol": "MSFT", "limit": 5})
    assert a.request_hash() == b.request_hash() != c.request_hash()
    assert FetchRequest("other", "splits", {"symbol": "AAPL", "limit": 5}).request_hash() != a.request_hash()


def test_fmp_skeleton_describes_itself_and_is_pinned_to_fmp():
    adapter = FmpAdapter()
    assert isinstance(adapter, ProviderAdapter)
    info = adapter.describe()
    assert (info.provider_id, info.host, info.default_trust) == ("fmp", HOST, "LOW")
    assert BASE_URL == f"https://{HOST}/stable/" and KEY_NAME == "FMP_PROVIDER_API_KEY"
    t = make_transport(KEY)
    assert (t.host, t.base_url, t.auth, t.auth_name) == (HOST, BASE_URL, "header", "apikey")
    for call in (  # an unknown dataset is refused before anything is read or written
        lambda: adapter.validate("x", Path(".")),
        lambda: adapter.curate("x", Path("."), Path(".")),
        lambda: adapter.promote("x", Path(".")),
    ):
        with pytest.raises(ProviderConfigError, match="unknown FMP dataset"):
            call()


# ── packaging guarantees ─────────────────────────────────────────────────────
def test_package_imports_only_the_standard_library():
    code = (
        "import sys; sys.path.insert(0, r'%s');"
        "import backtesting.providers.fmp, backtesting.providers.transport;"
        "import backtesting.providers.catalog, backtesting.providers.paging, backtesting.providers.usage;"
        "import backtesting.providers.ingest, backtesting.providers.validate;"
        "import backtesting.providers.registry, backtesting.providers.promote;"
        "import backtesting.providers.fmp.checks, backtesting.providers.fmp.curators;"
        "backtesting.providers.fmp.load_fmp_catalog();"
        "backtesting.providers.fmp.FmpAdapter().registry();"
        "bad = sorted(m for m in ('pandas','numpy','pyarrow','requests','boto3','qe') if m in sys.modules);"
        "print(bad); sys.exit(1 if bad else 0)"
    ) % (_REPO / "services")
    out = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stdout + out.stderr


def test_engine_packages_do_not_import_the_provider_layer():
    offenders = [
        str(p.relative_to(_REPO))
        for p in (_REPO / "qe").rglob("*.py")
        if "backtesting.providers" in p.read_text(encoding="utf-8", errors="replace")
    ]
    assert offenders == []


def test_probe_self_test_still_passes_on_the_shared_transport():
    out = subprocess.run(
        [sys.executable, str(_REPO / "scripts" / "backtest" / "probe_fmp_api.py"), "--self-test"],
        capture_output=True, text=True, timeout=120,
    )
    assert out.returncode == 0, out.stdout[-2000:] + out.stderr[-2000:]
    assert "SELF-TEST PASSED" in out.stdout
