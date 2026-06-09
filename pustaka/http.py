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
from typing import Any, Dict, Optional, Tuple

from pustaka.io import guess_extension, try_filename_from_content_disposition

DEFAULT_USER_AGENT = "Mozilla/5.0 (compatible; pustaka-taratsa-scraper/1.0)"

# Chunk size used when streaming downloads to disk. 128 KB is a good default:
# small enough to flush progress on slow links, large enough to keep
# syscalls in check on fast links.
DEFAULT_CHUNK_SIZE = 1024 * 128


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
    context = ssl._create_unverified_context() if insecure_ssl else None
    last_err: Optional[Exception] = None
    for attempt in range(retries + 1):
        try:
            with _open(url, timeout_s=timeout_s, context=context) as resp:
                charset = resp.headers.get_content_charset() or "utf-8"
                return resp.read().decode(charset, errors="replace")
        except urllib.error.HTTPError as e:
            last_err = e
            # 429 / 503: honor Retry-After if present
            delay = _respect_retry_after(e.headers)
            if attempt >= retries:
                break
            time.sleep(
                delay if delay is not None else _sleep_for_retry(attempt, backoff_s)
            )
        except (urllib.error.URLError, socket.timeout) as e:
            last_err = e
            if attempt >= retries:
                break
            time.sleep(_sleep_for_retry(attempt, backoff_s))
    assert last_err is not None  # noqa: S101 - last_err is set when loop exits without returning
    raise last_err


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
    context = ssl._create_unverified_context() if insecure_ssl else None
    last_err: Optional[Exception] = None
    for attempt in range(retries + 1):
        try:
            with _open(url, timeout_s=timeout_s, context=context) as resp:
                return resp.read(), resp.headers.get("Content-Type")
        except urllib.error.HTTPError as e:
            last_err = e
            delay = _respect_retry_after(e.headers)
            if attempt >= retries:
                break
            time.sleep(
                delay if delay is not None else _sleep_for_retry(attempt, backoff_s)
            )
        except (urllib.error.URLError, socket.timeout) as e:
            last_err = e
            if attempt >= retries:
                break
            time.sleep(_sleep_for_retry(attempt, backoff_s))
    assert last_err is not None  # noqa: S101
    raise last_err


# ----- public: streaming downloader -------------------------------------------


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
    context = ssl._create_unverified_context() if insecure_ssl else None
    last_err: Optional[Exception] = None
    for attempt in range(retries + 1):
        try:
            with _open(url, timeout_s=timeout_s, context=context) as resp:
                content_type = resp.headers.get("Content-Type")
                content_disposition = resp.headers.get("Content-Disposition")
                tmp = dest_path + ".part"
                with open(tmp, "wb") as f:
                    while True:
                        chunk = resp.read(chunk_size)
                        if not chunk:
                            break
                        f.write(chunk)
                os.replace(tmp, dest_path)
                if os.path.exists(dest_path) and os.path.getsize(dest_path) == 0:
                    try:
                        os.remove(dest_path)
                    except OSError:
                        pass
                    raise RuntimeError("downloaded file is 0 bytes")
                # Decide the file's "extension" — prefer Content-Disposition.
                filename = try_filename_from_content_disposition(content_disposition)
                if filename and "." in filename:
                    return filename.split(".")[-1].lower()
                return guess_extension(content_type)
        except urllib.error.HTTPError as e:
            last_err = e
            delay = _respect_retry_after(e.headers)
            if attempt >= retries:
                break
            time.sleep(
                delay if delay is not None else _sleep_for_retry(attempt, backoff_s)
            )
        except (urllib.error.URLError, socket.timeout, OSError) as e:
            last_err = e
            if attempt >= retries:
                break
            time.sleep(_sleep_for_retry(attempt, backoff_s))
        finally:
            tmp = dest_path + ".part"
            if os.path.exists(tmp):
                try:
                    os.remove(tmp)
                except OSError:
                    pass
    assert last_err is not None  # noqa: S101
    raise last_err
