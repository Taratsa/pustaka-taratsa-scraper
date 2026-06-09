"""Parallel download helper used by per-source scrapers.

The pattern: take a list of "items" (one per book / file / chapter), a
``worker`` callable that handles a single item, and a ``concurrency``
count. Returns the list of results in input order.

Why this lives in ``pustaka`` rather than being copy-pasted into each
scraper: the recipe is identical, the failure modes (worker exception,
worker timeout, order preservation) are identical, and we want one
place to add structured logging + a graceful-shutdown story later.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Callable, Iterable, List, Sequence, TypeVar

T = TypeVar("T")
R = TypeVar("R")


def run_parallel(
    items: Sequence[T],
    worker: Callable[[T], R],
    *,
    concurrency: int,
) -> List[R]:
    """Run ``worker(item)`` over ``items`` with at most ``concurrency`` workers.

    - ``concurrency <= 1`` runs sequentially (the executor round-trip is
      not worth it for a single worker).
    - Results are returned in the same order as ``items``, regardless of
      which worker finished first.
    - A worker exception is re-raised after the loop completes; other
      workers' results are discarded. This is the most useful semantics
      for scrapers (we want to know about the first failure, not silently
      accumulate them).
    """
    if concurrency <= 1 or len(items) <= 1:
        return [worker(it) for it in items]

    results: List[R] = [None] * len(items)  # type: ignore[list-item]
    with ThreadPoolExecutor(max_workers=concurrency) as ex:
        futures = {ex.submit(worker, it): i for i, it in enumerate(items)}
        for fut in as_completed(futures):
            i = futures[fut]
            # Propagate the first failure; the executor's shutdown waits
            # for in-flight workers either way.
            results[i] = fut.result()
    return results
