#!/usr/bin/env python3
"""Download Langka Logos scan PDFs through the logged-in Chrome reader.

langka.logosid.app only serves a scan through its range reader: a same-origin
``GET /i/<ID>/pdf`` carrying ``x-ls-reader: 1`` and ``Range`` headers. Direct
clients get 403 ``Akses otomatis tidak diizinkan`` and the route returns 416
without the reader header, so this script drives the real browser over the
DevTools Protocol: it opens the item's ``/i/<ID>/baca`` reader page in Chrome
and fetches the scan in 512 KiB ranges from the page context, the same way
``reader.js`` does.

Chrome must be logged in to langka.logosid.app: the reader is limited per
account per day, and opening an item's ``/baca`` page uses one PDF read.

Example (Chrome started with ``--remote-debugging-port=9222``, or an omp
browser-relay port such as ``http://127.0.0.1:53943``)::

    uv run python scrape_langka_reader.py LGK-28200 --cdp-url http://127.0.0.1:53943
"""

from __future__ import annotations

import argparse
import base64
import json
import logging
import os
import re
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Optional, Sequence

import websocket

from pustaka.config import get_layout

LOG = logging.getLogger("scrape_langka_reader")

BASE_URL = "https://langka.logosid.app"
DEFAULT_CDP_URL = "http://127.0.0.1:9222"
DEFAULT_CHUNK_SIZE = 512 * 1024  # same range size reader.js requests
READER_HEADER = "x-ls-reader"
_LAYOUT = get_layout("langka_logos")
DEFAULT_OUT_DIR = _LAYOUT.files_dir

_CONTENT_RANGE_RE = re.compile(r"bytes (\d+)-(\d+)/(\d+)")
_ITEM_ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]*")
_URL_ID_RE = re.compile(r"/i/([^/?#]+)")


class CDPError(RuntimeError):
    """Chrome DevTools Protocol call failed or is unreachable."""


class DownloadError(RuntimeError):
    """The scan could not be read or is not a valid PDF."""


def parse_item_id(value: str) -> str:
    """Return the item id from ``LGK-28200`` or any ``/i/<id>/...`` URL."""
    value = value.strip()
    match = _URL_ID_RE.search(value)
    candidate = match.group(1) if match else value
    if not _ITEM_ID_RE.fullmatch(candidate):
        raise ValueError(f"not a Langka item id or /i/<id>/baca URL: {value!r}")
    return candidate


def parse_content_range(header: Optional[str]) -> tuple[int, int, int]:
    """Parse ``bytes <first>-<last>/<total>`` into ints."""
    match = _CONTENT_RANGE_RE.fullmatch((header or "").strip())
    if not match:
        raise DownloadError(f"unexpected Content-Range: {header!r}")
    return int(match.group(1)), int(match.group(2)), int(match.group(3))


class CDP:
    """Minimal browser-level DevTools Protocol client (flattened sessions)."""

    def __init__(self, endpoint: str, timeout_s: float = 60.0):
        if endpoint.startswith(("ws://", "wss://")):
            ws_url = endpoint
        else:
            version_url = endpoint.rstrip("/") + "/json/version"
            try:
                with urllib.request.urlopen(version_url, timeout=10) as response:
                    version = json.load(response)
            except (urllib.error.URLError, OSError, ValueError) as exc:
                raise CDPError(
                    f"cannot reach Chrome DevTools at {version_url}: {exc}; start Chrome "
                    "with --remote-debugging-port=9222 or pass --cdp-url with the relay address"
                ) from exc
            ws_url = version.get("webSocketDebuggerUrl")
            if not ws_url:
                raise CDPError(f"{version_url} did not advertise a webSocketDebuggerUrl")
        self._ws = websocket.create_connection(
            ws_url, timeout=timeout_s, suppress_origin=True
        )
        self._next_id = 0

    def __enter__(self) -> "CDP":
        return self

    def __exit__(self, *_exc) -> None:
        self.close()

    def close(self) -> None:
        try:
            self._ws.close()
        except Exception:  # noqa: BLE001 - closing a dead socket is fine
            pass

    def call(
        self,
        method: str,
        params: Optional[dict] = None,
        session_id: Optional[str] = None,
    ) -> dict:
        self._next_id += 1
        request_id = self._next_id
        message = {"id": request_id, "method": method, "params": params or {}}
        if session_id:
            message["sessionId"] = session_id
        try:
            self._ws.send(json.dumps(message))
            while True:
                raw = self._ws.recv()
                if not raw:
                    raise CDPError(f"{method}: DevTools socket closed")
                reply = json.loads(raw)
                if reply.get("id") != request_id:
                    continue
                if "error" in reply:
                    raise CDPError(f"{method}: {reply['error']}")
                return reply.get("result", {})
        except websocket.WebSocketException as exc:
            raise CDPError(f"{method}: {exc}") from exc


def _evaluate_json(cdp: CDP, session_id: str, expression: str) -> dict:
    result = cdp.call(
        "Runtime.evaluate",
        {"expression": expression, "awaitPromise": True, "returnByValue": True},
        session_id,
    )
    if result.get("exceptionDetails"):
        raise CDPError(f"page script failed: {str(result['exceptionDetails'])[:300]}")
    value = result.get("result", {}).get("value")
    if not isinstance(value, str):
        raise CDPError(f"page script returned {value!r}")
    return json.loads(value)


_JS_PAGE_STATE = "JSON.stringify({href: location.href, ready: document.readyState})"

_JS_FETCH_RANGE = """(async () => {
  const r = await fetch("/i/%s/pdf", {
    headers: {Range: "bytes=%d-%d", "%s": "1"},
    credentials: "same-origin", cache: "no-store"
  });
  const buf = new Uint8Array(await r.arrayBuffer());
  if (r.status !== 206) {
    let text = "";
    try { text = new TextDecoder().decode(buf); } catch (_) {}
    return JSON.stringify({status: r.status, text: text.slice(0, 300)});
  }
  let s = "";
  const step = 0x8000;
  for (let i = 0; i < buf.length; i += step) s += String.fromCharCode.apply(null, buf.subarray(i, i + step));
  return JSON.stringify({status: r.status, contentRange: r.headers.get("Content-Range"), b64: btoa(s)});
})()"""


class ReaderPage:
    """One Chrome tab on the item's ``/i/<ID>/baca`` reader page."""

    def __init__(self, cdp: CDP, item_id: str, load_timeout_s: float = 60.0):
        self.cdp = cdp
        self.item_id = item_id
        self.session_id = ""
        self.target_id = cdp.call("Target.createTarget", {"url": "about:blank"})[
            "targetId"
        ]
        try:
            self.session_id = cdp.call(
                "Target.attachToTarget", {"targetId": self.target_id, "flatten": True}
            )["sessionId"]
            self._load(load_timeout_s)
        except Exception:
            self.close()
            raise

    def _load(self, timeout_s: float) -> None:
        url = f"{BASE_URL}/i/{self.item_id}/baca"
        self.cdp.call("Page.navigate", {"url": url}, self.session_id)
        expected_path = f"/i/{self.item_id}/baca"
        deadline = time.monotonic() + timeout_s
        href = ""
        while time.monotonic() < deadline:
            state = _evaluate_json(self.cdp, self.session_id, _JS_PAGE_STATE)
            href = state.get("href") or ""
            if state.get("ready") == "complete" and href != "about:blank":
                if expected_path in href:
                    return
                raise DownloadError(
                    f"{self.item_id}: reader page did not load; landed on {href!r} "
                    "(sign in to langka.logosid.app in Chrome)"
                )
            time.sleep(0.25)
        raise DownloadError(f"{self.item_id}: reader page timed out ({href!r})")

    def fetch_range(self, begin: int, end: int) -> tuple[bytes, int]:
        """Fetch ``bytes=begin-end`` from the reader route; returns (data, total)."""
        script = _JS_FETCH_RANGE % (self.item_id, begin, end, READER_HEADER)
        payload = _evaluate_json(self.cdp, self.session_id, script)
        status = payload.get("status")
        if status != 206:
            message = (payload.get("text") or "").strip()
            raise DownloadError(
                f"{self.item_id}: GET /i/{self.item_id}/pdf bytes {begin}-{end} "
                f"-> HTTP {status}: {message}"
            )
        first, last, total = parse_content_range(payload.get("contentRange"))
        data = base64.b64decode(payload.get("b64") or "")
        if first != begin or last != begin + len(data) - 1:
            raise DownloadError(
                f"{self.item_id}: asked bytes {begin}-{end}, got {first}-{last}"
            )
        return data, total

    def close(self) -> None:
        if self.session_id:
            try:
                self.cdp.call("Target.detachFromTarget", {"sessionId": self.session_id})
            except CDPError:
                pass
        try:
            self.cdp.call("Target.closeTarget", {"targetId": self.target_id})
        except CDPError:
            pass


def download_pdf(
    reader: ReaderPage,
    dest: Path,
    chunk_size: int = DEFAULT_CHUNK_SIZE,
) -> Path:
    """Fetch the whole scan into ``dest`` (resumes from ``.part``)."""
    part = dest.with_name(dest.name + ".part")
    dest.parent.mkdir(parents=True, exist_ok=True)

    probe, total = reader.fetch_range(0, 0)
    if len(probe) != 1:
        raise DownloadError(f"{reader.item_id}: probe returned {len(probe)} bytes")
    if total < 5:
        raise DownloadError(f"{reader.item_id}: scan is only {total} bytes")

    start = part.stat().st_size if part.exists() else 0
    if start > total:
        part.unlink()
        start = 0
    if start:
        LOG.info("%s: resuming at %d/%d bytes", reader.item_id, start, total)

    while start < total:
        end = min(start + chunk_size, total) - 1
        data, resp_total = reader.fetch_range(start, end)
        if resp_total != total:
            raise DownloadError(
                f"{reader.item_id}: total changed {total} -> {resp_total}"
            )
        if not data:
            raise DownloadError(f"{reader.item_id}: empty range {start}-{end}")
        with part.open("ab") as handle:
            handle.write(data)
        start += len(data)
        LOG.info("%s: %d/%d bytes", reader.item_id, start, total)

    if part.stat().st_size != total:
        raise DownloadError(
            f"{reader.item_id}: wrote {part.stat().st_size} bytes, expected {total}"
        )
    with part.open("rb") as handle:
        magic = handle.read(5)
    if magic != b"%PDF-":
        part.unlink()
        raise DownloadError(f"{reader.item_id}: response is not a PDF (magic {magic!r})")
    os.replace(part, dest)
    return dest


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Download Langka Logos scan PDFs through the logged-in Chrome reader"
    )
    parser.add_argument(
        "items",
        nargs="+",
        help="Langka item ids (LGK-28200) or /i/<id>/baca URLs",
    )
    parser.add_argument(
        "--cdp-url",
        default=os.environ.get("LANGKA_CDP_URL", DEFAULT_CDP_URL),
        help="Chrome DevTools HTTP or WebSocket endpoint "
        f"(default: {DEFAULT_CDP_URL}, or $LANGKA_CDP_URL)",
    )
    parser.add_argument(
        "--out-dir",
        default=DEFAULT_OUT_DIR,
        help=f"Directory for <ID>.pdf files (default: {DEFAULT_OUT_DIR})",
    )
    parser.add_argument(
        "--chunk-size",
        type=int,
        default=DEFAULT_CHUNK_SIZE,
        help=f"Bytes per range request (default: {DEFAULT_CHUNK_SIZE})",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Re-download even when <ID>.pdf already exists",
    )
    parser.add_argument(
        "--timeout-s",
        type=float,
        default=60.0,
        help="DevTools and reader-load timeout in seconds (default: 60)",
    )
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    args = build_parser().parse_args(argv)
    if args.chunk_size < 1:
        raise SystemExit("--chunk-size must be >= 1")
    try:
        item_ids = [parse_item_id(value) for value in args.items]
    except ValueError as exc:
        raise SystemExit(str(exc))

    out_dir = Path(args.out_dir).expanduser()
    out_dir.mkdir(parents=True, exist_ok=True)
    failures: list[str] = []
    try:
        with CDP(args.cdp_url, timeout_s=args.timeout_s) as cdp:
            for item_id in item_ids:
                dest = out_dir / f"{item_id}.pdf"
                if dest.exists() and dest.stat().st_size > 0 and not args.force:
                    LOG.info("%s exists (%d bytes), skipping", dest, dest.stat().st_size)
                    continue
                LOG.info("%s: opening reader page", item_id)
                try:
                    reader = ReaderPage(cdp, item_id, load_timeout_s=args.timeout_s)
                    try:
                        saved = download_pdf(reader, dest, args.chunk_size)
                    finally:
                        reader.close()
                except (CDPError, DownloadError) as exc:
                    LOG.error("%s: %s", item_id, exc)
                    failures.append(item_id)
                    continue
                LOG.info("%s: saved %s (%d bytes)", item_id, saved, saved.stat().st_size)
    except CDPError as exc:
        LOG.error("%s", exc)
        return 1

    if failures:
        LOG.error("failed: %s", ", ".join(failures))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
