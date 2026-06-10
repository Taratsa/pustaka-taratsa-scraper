"""Unit tests for pustaka/http.py.

We don't hit the network. The Retry-After parser is tested directly, and the
public helpers are exercised against an in-process http.server so the real
urllib code path runs end-to-end.
"""

from __future__ import annotations

import http.server
import json
import socket
import threading
import time
from email.message import Message
from email.utils import formatdate
from typing import Any, Callable, Dict, Tuple

import pytest

from pustaka.http import (
    DEFAULT_CHUNK_SIZE,
    _request_with_retry,
    _respect_retry_after,
    _sleep_for_retry,
    download_to_path,
    http_get_bytes,
    http_get_json,
    http_get_text,
)

# ----- _respect_retry_after --------------------------------------------------


def test_retry_after_integer_seconds() -> None:
    assert _respect_retry_after({"Retry-After": "5"}) == 5.0


def test_retry_after_absent_returns_none() -> None:
    assert _respect_retry_after({}) is None
    assert _respect_retry_after(None) is None


def test_retry_after_zero_is_valid() -> None:
    assert _respect_retry_after({"Retry-After": "0"}) == 0.0


def test_retry_after_http_date() -> None:
    future = time.time() + 60
    delay = _respect_retry_after(
        {"Retry-After": formatdate(timeval=future, usegmt=True)}
    )
    assert delay is not None
    # Should be ~60s, give or take a second for clock skew.
    assert 55.0 <= delay <= 65.0


def test_retry_after_garbage_returns_none() -> None:
    assert _respect_retry_after({"Retry-After": "not-a-number-or-date"}) is None


def test_retry_after_accepts_http_message() -> None:
    """urllib's HTTPError.headers is an http.client.HTTPMessage, not a dict."""
    m = Message()
    m["Retry-After"] = "7"
    assert _respect_retry_after(m) == 7.0


# ----- _sleep_for_retry ------------------------------------------------------


def test_sleep_for_retry_caps_at_30s() -> None:
    # attempt=20 -> 0.5 * 2^20 = ~524288s, well above the cap.
    assert _sleep_for_retry(20, 0.5) <= 30.0


# ----- integration: in-process HTTP server -----------------------------------


class _Handler(http.server.BaseHTTPRequestHandler):
    """A tiny configurable HTTP handler.

    Each test that needs a server gets its own subclass with a private
    ``state`` dict; this avoids class-level mutation across tests and the
    ResourceWarning noise that comes from GC of urllib/HTTPError instances.
    """

    state: Dict[str, Any] = {
        "status": 200,
        "headers": {},
        "body": b"ok",
        "request_count": 0,
    }

    def do_GET(self):  # noqa: N802 (BaseHTTPRequestHandler API)
        st = type(self).state
        st["request_count"] += 1
        self.send_response(st["status"])
        for k, v in st["headers"].items():
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(st["body"])))
        self.end_headers()
        self.wfile.write(st["body"])

    def log_message(self, format, *args):  # silence stderr
        pass


def _start_server() -> Tuple[Callable[[], None], str, Dict[str, Any], type]:
    """Start an HTTP server on a free port.

    Returns ``(stop, base_url, state, handler_class)``. Tests that need to
    monkey-patch the handler to inject a one-off failure response can
    assign to ``handler_class.do_GET``.
    """
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()

    state: Dict[str, Any] = {
        "status": 200,
        "headers": {},
        "body": b"ok",
        "request_count": 0,
    }

    class _PerTestHandler(_Handler):
        pass

    _PerTestHandler.state = state

    server = http.server.HTTPServer(("127.0.0.1", port), _PerTestHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    def stop():
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)

    return stop, f"http://127.0.0.1:{port}", state, _PerTestHandler


def test_http_get_text_ok() -> None:
    stop, base, state, _h = _start_server()
    try:
        state["body"] = b"hello world"
        out = http_get_text(base + "/", timeout_s=5, retries=0, backoff_s=0)
        assert out == "hello world"
    finally:
        stop()


def test_http_get_json_ok() -> None:
    stop, base, state, _h = _start_server()
    try:
        state["headers"] = {"Content-Type": "application/json"}
        state["body"] = json.dumps({"k": "v"}).encode()
        out = http_get_json(base + "/", timeout_s=5, retries=0, backoff_s=0)
        assert out == {"k": "v"}
    finally:
        stop()


def test_http_get_bytes_returns_content_type() -> None:
    stop, base, state, _h = _start_server()
    try:
        state["headers"] = {"Content-Type": "application/pdf"}
        state["body"] = b"%PDF-fake"
        body, ct = http_get_bytes(base + "/", timeout_s=5, retries=0, backoff_s=0)
        assert body == b"%PDF-fake"
        assert ct == "application/pdf"
    finally:
        stop()


def test_download_to_path_creates_file(tmp_path) -> None:
    stop, base, state, _h = _start_server()
    try:
        state["headers"] = {"Content-Type": "application/pdf"}
        state["body"] = b"%PDF-1.4\nhello\n"
        dest = tmp_path / "out.pdf"
        ext = download_to_path(
            base + "/", str(dest), timeout_s=5, retries=0, backoff_s=0
        )
        assert ext == "pdf"
        assert dest.exists()
        assert dest.read_bytes() == state["body"]
    finally:
        stop()


def test_download_to_path_cleans_up_partial_on_failure(tmp_path) -> None:
    """If we fail after streaming some bytes, the .part file must be removed."""
    stop, base, state, _h = _start_server()
    try:
        state["status"] = 500
        state["body"] = b"nope"
        dest = tmp_path / "out.pdf"
        with pytest.raises(Exception):
            download_to_path(base + "/", str(dest), timeout_s=5, retries=0, backoff_s=0)
        assert not dest.exists()
        assert not (tmp_path / "out.pdf.part").exists()
    finally:
        stop()


def test_download_to_path_removes_zero_byte_file(tmp_path) -> None:
    stop, base, state, _h = _start_server()
    try:
        state["body"] = b""
        dest = tmp_path / "out.pdf"
        with pytest.raises(RuntimeError, match="0 bytes"):
            download_to_path(base + "/", str(dest), timeout_s=5, retries=0, backoff_s=0)
        assert not dest.exists()
        assert not (tmp_path / "out.pdf.part").exists()
    finally:
        stop()


def test_http_get_retries_on_500_then_succeeds() -> None:
    """A 500 on the first try should be retried; we get a 200 on the second."""
    stop, base, state, handler = _start_server()
    try:
        # Use a flag on the state dict to know whether the next call should
        # succeed (avoids the chicken-and-egg with request_count incrementing).
        state["first_call_500"] = True
        original_do_get = handler.__mro__[1].do_GET  # _Handler.do_GET

        def first_500_then_200(self):
            if state.get("first_call_500"):
                state["first_call_500"] = False
                self.send_response(500)
                self.send_header("Content-Length", "2")
                self.end_headers()
                self.wfile.write(b"no")
            else:
                original_do_get(self)

        handler.do_GET = first_500_then_200
        out = http_get_text(base + "/", timeout_s=5, retries=2, backoff_s=0)
        assert out == "ok"
        # The patched first call short-circuited the original do_GET, so the
        # counter only reflects the successful second call.
        assert state["request_count"] == 1
    finally:
        stop()


def test_http_get_honors_retry_after_header() -> None:
    """A 503 with Retry-After: 1 should cause a delay of >= 1 second."""
    stop, base, state, handler = _start_server()
    try:
        state["first_call_503"] = True
        original_do_get = handler.__mro__[1].do_GET

        def first_503_then_200(self):
            if state.get("first_call_503"):
                state["first_call_503"] = False
                self.send_response(503)
                self.send_header("Retry-After", "1")
                self.send_header("Content-Length", "2")
                self.end_headers()
                self.wfile.write(b"no")
            else:
                original_do_get(self)

        handler.do_GET = first_503_then_200
        start = time.monotonic()
        out = http_get_text(base + "/", timeout_s=5, retries=2, backoff_s=0)
        elapsed = time.monotonic() - start
        assert out == "ok"
        # We honored the Retry-After (>= 1s), but didn't get capped at 30s.
        assert elapsed >= 0.9
        assert elapsed < 5.0
        # First call short-circuited the original; only the 2nd increments.
        assert state["request_count"] == 1
    finally:
        stop()


# ----- _request_with_retry ---------------------------------------------------


def test_request_with_retry_exhausts_and_raises_last_error() -> None:
    """With retries=2, _request_with_retry should make exactly 3 attempts
    and raise the last exception it caught."""
    stop, base, state, handler = _start_server()
    try:
        state["status"] = 500
        state["body"] = b"nope"
        calls = {"n": 0}

        def on_resp(_resp):
            calls["n"] += 1

        with pytest.raises(Exception):
            _request_with_retry(
                base + "/",
                timeout_s=5,
                retries=2,
                backoff_s=0,
                insecure_ssl=False,
                on_response=on_resp,
            )
        # 1 initial attempt + 2 retries = 3 attempts total.
        # (on_response never runs because _open raises HTTPError on the 500.)
        assert calls["n"] == 0
        assert state["request_count"] == 3
    finally:
        stop()


def test_request_with_retry_transient_exception_then_success() -> None:
    """A non-HTTPError exception (here ``OSError``) should be retried with
    backoff, and the success path should run on a later attempt. Proves the
    default ``retryable`` tuple covers ``OSError`` (the latent gap that the
    refactor closed)."""
    stop, base, state, _h = _start_server()
    try:
        # _open raises HTTPError on 4xx/5xx via urlopen. To exercise the
        # ``except retryable`` branch we monkey-patch _open to raise OSError
        # on the first call and succeed on subsequent calls.
        import pustaka.http as http_mod

        original_open = http_mod._open
        call_state = {"n": 0}

        def flaky_open(url, **kwargs):
            call_state["n"] += 1
            if call_state["n"] == 1:
                raise OSError("simulated transient")
            return original_open(url, **kwargs)

        http_mod._open = flaky_open
        try:
            result = _request_with_retry(
                base + "/",
                timeout_s=5,
                retries=2,
                backoff_s=0,
                insecure_ssl=False,
                on_response=lambda r: r.read(),
            )
        finally:
            http_mod._open = original_open
        assert result == state["body"]
        assert call_state["n"] == 2  # one transient failure + one success
    finally:
        stop()


# ----- defaults sanity -------------------------------------------------------


def test_default_chunk_size_is_128kb() -> None:
    # 128 KB — a good default for streaming downloads.
    assert DEFAULT_CHUNK_SIZE == 1024 * 128
