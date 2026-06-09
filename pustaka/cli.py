"""Shared argparse helpers so every scraper exposes the same HTTP knobs."""

from __future__ import annotations

import argparse
from typing import Protocol


class _Parser(Protocol):
    def add_argument(self, *args, **kwargs): ...


def add_http_args(parser: _Parser) -> None:
    """Add the common --timeout-s/--retries/--backoff-s/--sleep-s args."""
    parser.add_argument("--timeout-s", type=int, default=30)
    parser.add_argument("--retries", type=int, default=3)
    parser.add_argument("--backoff-s", type=float, default=0.5)
    parser.add_argument(
        "--sleep-s",
        type=float,
        default=0.1,
        help="Sleep between sequential page requests",
    )
    parser.add_argument(
        "--insecure-ssl",
        action="store_true",
        help="Allow invalid TLS certificates (for some hosts)",
    )
    parser.add_argument(
        "--concurrency",
        type=int,
        default=4,
        help="Number of parallel download workers (default: 4)",
    )


def add_out_dir_args(parser: _Parser, *, default: str = "output") -> None:
    """Add the --out-dir / --files-dir pair used by most scrapers."""
    parser.add_argument(
        "--out-dir", default=default, help=f"Output directory (default: {default})"
    )
