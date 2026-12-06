"""Shared retry loop for rate limits and transient HTTP failures."""

from __future__ import annotations

from collections.abc import Callable
from typing import TypeVar

from x_job_radar.errors import RetryableError

T = TypeVar("T")
Sleeper = Callable[[float], None]


def with_retries(operation: Callable[[], T], *, retries: int, sleeper: Sleeper) -> T:
    """Run `operation` up to `retries` times. RetryableError carries the wait."""
    delay = 1.0
    last: RetryableError | None = None
    for attempt in range(1, retries + 1):
        try:
            return operation()
        except RetryableError as exc:
            last = exc
            if attempt == retries:
                break
            wait = delay if exc.retry_after is None else exc.retry_after
            sleeper(max(0.0, min(float(wait), 60.0)))
            delay = min(delay * 2, 60.0)
    assert last is not None
    raise last
