"""Progress-bar helper for per-item scrape loops.

Wraps an iterable in a ``tqdm`` progress bar that is automatically
suppressed when ``sys.stderr`` is not a TTY (so unit tests and CI runs
don't see visual noise, but interactive users get the live counter).

The helper also takes a ``log_every`` keyword that periodically emits a
structured ``LOG.info`` summary line — useful for shipping a count
metric to a log aggregator while still showing the user a progress bar.
"""

from __future__ import annotations

import logging
import os
import sys
from typing import Iterable, Iterator, TypeVar

from tqdm import tqdm

T = TypeVar("T")
LOG = logging.getLogger(__name__)

# When set to 1, tqdm shows the bar on a TTY but quietly drops to no
# output when stderr is redirected. We default to this everywhere because
# the scrapers run both interactively and in cron / CI.
DEFAULT_DISABLE = not (sys.stderr.isatty() and not os.environ.get("CI"))


def iter_with_progress(
    items: Iterable[T],
    *,
    desc: str = "",
    log_every: int = 0,
) -> Iterator[T]:
    """Iterate ``items`` with a live tqdm bar, yielding one item at a time.

    Args:
        items: The collection to iterate over. Length is read eagerly so
            tqdm can show the total; pass a list, not a generator.
        desc: Short label shown before the bar (``"PDF download"`` etc).
        log_every: If > 0, emit ``LOG.info("desc: i/N done")`` every
            N items. Useful for log-shipped metrics.

    The bar is suppressed when ``sys.stderr`` is not a TTY or when the
    ``CI`` environment variable is set, so the helper is safe to use
    in unit tests and in CI without any extra plumbing.
    """
    items = list(items)  # tqdm needs to know the length up-front
    if log_every > 0 and items:
        LOG.info("%s: starting (%d items)", desc or "iter", len(items))
    bar = tqdm(
        items,
        desc=desc,
        disable=DEFAULT_DISABLE,
        file=sys.stderr,
        mininterval=0.5,  # don't spam the bar updates
    )
    try:
        for i, item in enumerate(bar, start=1):
            yield item
            if log_every > 0 and i % log_every == 0 and i != len(items):
                LOG.info("%s: %d/%d done", desc or "iter", i, len(items))
        if log_every > 0 and items:
            LOG.info("%s: %d/%d done", desc or "iter", len(items), len(items))
    finally:
        bar.close()
