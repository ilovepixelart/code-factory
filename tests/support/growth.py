"""How a piece of work grows with its input, measured so that load on the machine cancels out.

A fixed time budget fails when other work slows the machine; the ratio of two sizes measured back
to back does not. Four times the input takes about four times as long when the work is linear
and about sixteen times when it is quadratic, so `LINEAR_BOUND` separates the two.
"""

import time
from collections.abc import Callable
from statistics import median

FACTOR = 4
LINEAR_BOUND = 8.0
REPEATS = 3
RESOLUTION_S = 1e-4  # below this the clock says nothing; the smaller size must take longer


def _elapsed(work: Callable[[int], object], size: int) -> float:
    started = time.thread_time()
    work(size)
    return time.thread_time() - started


def growth(work: Callable[[int], object], size: int) -> float:
    """Median paired CPU-time ratio for two sizes, after warming both paths."""
    large = FACTOR * size
    work(size)
    work(large)
    ratios = []
    for _ in range(REPEATS):
        small_time = _elapsed(work, size)
        large_time = _elapsed(work, large)
        ratios.append(large_time / max(small_time, RESOLUTION_S))
    return median(ratios)
