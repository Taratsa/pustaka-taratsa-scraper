"""Unit tests for pustaka/parallel.py."""

from __future__ import annotations

import threading
import time

import pytest

from pustaka.parallel import run_parallel


def test_run_parallel_empty_input() -> None:
    assert run_parallel([], lambda x: x, concurrency=4) == []


def test_run_parallel_preserves_input_order() -> None:
    """Even when workers finish out of order, the result list is stable."""
    items = list(range(10))

    # Slower workers for higher indices — so they finish *after* the
    # lower-index ones if scheduled concurrently.
    def worker(i: int) -> int:
        time.sleep((10 - i) * 0.01)
        return i * 10

    out = run_parallel(items, worker, concurrency=5)
    assert out == [i * 10 for i in items]


def test_run_parallel_single_worker_path() -> None:
    """concurrency=1 must not spin up an executor (cheap path)."""
    items = [1, 2, 3]
    out = run_parallel(items, lambda x: x + 1, concurrency=1)
    assert out == [2, 3, 4]


def test_run_parallel_propagates_first_exception() -> None:
    """If a worker raises, the exception surfaces to the caller."""

    def worker(x: int) -> int:
        if x == 2:
            raise ValueError("boom")
        return x

    with pytest.raises(ValueError, match="boom"):
        run_parallel([1, 2, 3], worker, concurrency=2)


def test_run_parallel_runs_concurrently() -> None:
    """Five items each sleeping 0.2s should finish in ~0.2s with 5 workers."""
    items = [None] * 5
    start = time.monotonic()
    run_parallel(items, lambda _: time.sleep(0.2), concurrency=5)
    elapsed = time.monotonic() - start
    assert elapsed < 0.6, f"expected ~0.2s, got {elapsed:.2f}s"


def test_run_parallel_concurrency_above_item_count_works() -> None:
    """Workers that exceed items shouldn't deadlock or crash."""
    out = run_parallel([1, 2], lambda x: x * 2, concurrency=10)
    assert out == [2, 4]
