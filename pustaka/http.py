"""HTTP helpers with retries, backoff, and Retry-After honoring.

All functions in this module are thin wrappers around ``urllib.request`` so
we don't pull in a heavyweight dependency for what is essentially a
retry-loop. Every public helper:

- Sets a polite User-Agent.
- Supports ``timeout_s``, ``retries``, ``backoff_s`` parameters.
- Honors the ``Retry-After`` header on 429 / 503 responses (PR 5).
- Cleans up ``.part`` files on failed or partial downloads.
- Removes 0-byte files immediately (some hosts return an HTML shell).
"""

from __future__ import annotations

import json
import os
import random
import socket
import ssl
import time
import urllib.error
import urllib.request
from typing import Any, Callable, Dict, Optional, Tuple

from pustaka.io import guess_extension, try_filename_from_content_disposition

DEFAULT_USER_AGENT = (
    "PustakaTaratsa-Archiver/1.0 "
    "(https://pustaka.taratsa.id; non-commercial digital library; respects robots.txt)"
)

# Chunk size used when streaming downloads to disk. 128 KB is a good default:
# small enough to flush progress on slow links, large enough to keep
# syscalls in check on fast links.
DEFAULT_CHUNK_SIZE = 1024 * 128

# Transient (non-HTTPError) exceptions that should trigger a retry with
# backoff. ``HTTPError`` is handled separately in the retry loop so we can
# honor ``Retry-After``; everything else goes through this tuple. ``OSError``
# covers lower-level socket / file issues that ``URLError`` may not wrap on
# every platform.
_RETRYABLE_TRANSIENT: Tuple[type, ...] = (
    urllib.error.URLError,
    socket.timeout,
    OSError,
)


# ----- internal: retry/backoff helpers ---------------------------------------


def _sleep_for_retry(attempt: int, backoff_s: float) -> float:
    """Exponential backoff + jitter, capped at ~30s."""
    base = backoff_s * (2**attempt) + random.uniform(0, 0.25)
    return min(base, 30.0)


def _respect_retry_after(resp_headers) -> Optional[float]:
    """If the response headers carry a Retry-After, return the delay (seconds).

    Accepts either a ``dict`` (e.g. in unit tests) or an
    ``http.client.HTTPMessage`` (what ``urllib`` gives you on an HTTPError).
    Supports both the integer-seconds and HTTP-date forms. Returns None
    when the header is absent or unparseable.
    """
    if resp_headers is None:
        return None
    getter = getattr(resp_headers, "get", None)
    raw = getter("Retry-After") if callable(getter) else None
    if not raw:
        return None
    raw = raw.strip()
    # Integer seconds form
    try:
        return max(0.0, float(raw))
    except ValueError:
        pass
    # HTTP-date form
    from email.utils import parsedate_to_datetime

    try:
        target = parsedate_to_datetime(raw)
    except TypeError, ValueError:
        return None
    if target is None:
        return None
    now = time.time()
    return max(0.0, target.timestamp() - now)


def _open(url: str, *, timeout_s: int, context: Optional[ssl.SSLContext]):
    req = urllib.request.Request(
        url, headers={"User-Agent": DEFAULT_USER_AGENT}, method="GET"
    )
    if context is None:
        return urllib.request.urlopen(req, timeout=timeout_s)
    return urllib.request.urlopen(req, timeout=timeout_s, context=context)


def _request_with_retry(
    url: str,
    *,
    timeout_s: int,
    retries: int,
    backoff_s: float,
    insecure_ssl: bool,
    on_response: Callable[[Any], Any],
    retryable: Tuple[type, ...] = _RETRYABLE_TRANSIENT,
) -> Any:
    """GET ``url`` with retries; on success, call ``on_response(resp)``.

    ``on_response`` is invoked with the open response object (the body is
    still to be read) and is responsible for reading it and returning the
    value the caller wants. Any exception ``on_response`` raises is treated
    like an exception from the open itself: retried with backoff if it
    matches ``retryable``, otherwise propagated.

    On ``HTTPError``, ``Retry-After`` is honored when present, otherwise the
    exponential-backoff helper is used. After the retry budget is exhausted,
    the last exception is re-raised.
    """
    context = ssl._create_unverified_context() if insecure_ssl else None
    last_err: Optional[BaseException] = None
    for attempt in range(retries + 1):
        try:
            with _open(url, timeout_s=timeout_s, context=context) as resp:
                return on_response(resp)
        except urllib.error.HTTPError as e:
            last_err = e
            # 429 / 503: honor Retry-After if present
            delay = _respect_retry_after(e.headers)
            if attempt >= retries:
                break
            time.sleep(
                delay if delay is not None else _sleep_for_retry(attempt, backoff_s)
            )
        except retryable as e:
            last_err = e
            if attempt >= retries:
                break
            time.sleep(_sleep_for_retry(attempt, backoff_s))
    assert last_err is not None  # noqa: S101
    raise last_err


# ----- public: response readers ----------------------------------------------


def http_get_text(
    url: str,
    *,
    timeout_s: int,
    retries: int,
    backoff_s: float,
    insecure_ssl: bool = False,
) -> str:
    """GET ``url`` and return the body decoded as text."""

    def read_text(resp: Any) -> str:
        charset = resp.headers.get_content_charset() or "utf-8"
        return resp.read().decode(charset, errors="replace")

    return _request_with_retry(
        url,
        timeout_s=timeout_s,
        retries=retries,
        backoff_s=backoff_s,
        insecure_ssl=insecure_ssl,
        on_response=read_text,
    )


def http_get_json(
    url: str,
    *,
    timeout_s: int,
    retries: int,
    backoff_s: float,
    insecure_ssl: bool = False,
) -> Dict[str, Any]:
    """GET ``url`` and parse the body as JSON."""
    raw = http_get_text(
        url,
        timeout_s=timeout_s,
        retries=retries,
        backoff_s=backoff_s,
        insecure_ssl=insecure_ssl,
    )
    return json.loads(raw)


def http_get_bytes(
    url: str,
    *,
    timeout_s: int,
    retries: int,
    backoff_s: float,
    insecure_ssl: bool = False,
) -> Tuple[bytes, Optional[str]]:
    """GET ``url`` and return (body_bytes, content_type)."""

    def read_bytes(resp: Any) -> Tuple[bytes, Optional[str]]:
        return resp.read(), resp.headers.get("Content-Type")

    return _request_with_retry(
        url,
        timeout_s=timeout_s,
        retries=retries,
        backoff_s=backoff_s,
        insecure_ssl=insecure_ssl,
        on_response=read_bytes,
    )


# ----- public: streaming downloader -------------------------------------------


def _stream_response_to_disk(
    resp: Any, dest_path: str, chunk_size: int
) -> str:
    """Stream ``resp`` to ``dest_path`` via a ``.part`` staging file and
    return the file's extension.

    On any error (read failure, 0-byte detection, etc.) the partial
    ``.part`` file is removed so the caller can retry without leaving
    stale state on disk. The final ``dest_path`` is removed explicitly by
    the 0-byte branch below before raising; this helper never touches a
    successfully-written ``dest_path``.
    """
    content_type = resp.headers.get("Content-Type")
    content_disposition = resp.headers.get("Content-Disposition")
    tmp = dest_path + ".part"
    try:
        with open(tmp, "wb") as f:
            while True:
                chunk = resp.read(chunk_size)
                if not chunk:
                    break
                f.write(chunk)
        os.replace(tmp, dest_path)
        if os.path.exists(dest_path) and os.path.getsize(dest_path) == 0:
            os.remove(dest_path)
            raise RuntimeError("downloaded file is 0 bytes")
        # Decide the file's "extension" — prefer Content-Disposition.
        filename = try_filename_from_content_disposition(content_disposition)
        if filename and "." in filename:
            return filename.split(".")[-1].lower()
        return guess_extension(content_type)
    finally:
        # Clean up the staging file on any path that didn't complete the
        # ``os.replace`` (i.e. a read/write error). On success ``tmp`` is
        # gone; on the 0-byte branch ``dest_path`` is already gone too, so
        # this finally is a no-op.
        if os.path.exists(tmp):
            try:
                os.remove(tmp)
            except OSError:
                pass


def download_to_path(
    url: str,
    dest_path: str,
    *,
    timeout_s: int,
    retries: int,
    backoff_s: float,
    insecure_ssl: bool = False,
    chunk_size: int = DEFAULT_CHUNK_SIZE,
) -> str:
    """Stream ``url`` to ``dest_path``. Returns the file extension to use.

    The download is staged to ``dest_path + ".part"`` and atomically replaced
    via :func:`os.replace` once complete. Partial files are cleaned up on
    failure. A 0-byte response is treated as an error and the empty file is
    removed.
    """
    return _request_with_retry(
        url,
        timeout_s=timeout_s,
        retries=retries,
        backoff_s=backoff_s,
        insecure_ssl=insecure_ssl,
        on_response=lambda resp: _stream_response_to_disk(resp, dest_path, chunk_size),
    )
